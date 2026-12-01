# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Rate-master category-config STRUCTURAL VALIDATION -- the one predicate, in the service layer.

RELOCATED from `api/boq/rate_master.py` (the RM-4b editor's `update_rate_config` gate) on 2026-09-10
so that the IMPORT LOADER (`services/boq_rate_master/loader.py`) can run it too. It had to move DOWN:
the loader lives in `services/`, a service importing `api/` breaks the import-direction law, and no
placement inside `api/` avoids that -- the precedent is `services/boq_bcs/readiness.py` and the
`boq_category.persist` relocations. `api/boq/rate_master.py` re-imports every name below, so
`rate_master._validate_config`, `rate_master._KNOWN_DEF_KEYS`, `rate_master._KNOWN_STEP_TYPES` and
`rate_master._STEP_DIVISOR_SUFFIX` still resolve for the editor endpoint and the test suite.

NOTHING HERE MAY IMPORT FROM `nirmaan_stack.api` OR READ REQUEST CONTEXT. `frappe.throw` is the
only frappe surface used, and a ValidationError raised from here writes nothing.

Two callers, one predicate, deliberately: the editor validates BEFORE `doc.save`, the loader
validates BEFORE `_deactivate_scope` -- the same object in both places (discipline stamped,
per-category goldens merged), so a config that saves here cannot be refused there, and a config
the import refuses could never have been saved by hand either.
"""

import re

import frappe

# ── RM-4b: rate-master STRUCTURE EDITING (admin-only) ─────────────────────────────────────────────
# ONE whole-config replace endpoint: update_rate_config(name, config). This LIFTS the RM-4a
# "PARAM VALUES ONLY" boundary -- creating/deleting params, steps, conditions, and attribute
# definitions is now in scope. The submitted config is STRUCTURALLY VALIDATED server-side BEFORE any
# write (admin gate first): known step types only (the interpreter vocabulary); params dicts of finite
# numbers; conditions + component_band bands well-formed; attribute_definitions well-formed; a
# REFERENCE GUARD rejects removing a definition any pipeline references; no unknown top-level keys.
# The interpreter's EXECUTION semantics are OUT OF SCOPE and untouched -- validation accepts exactly the
# shapes the pure interpreter (ratePipelineInterpreter.ts) executes: a condition `when` is
# {attribute: scalar} EXACT-match (the only stored + executable shape -- range/in predicate OBJECTS are
# rejected, since the interpreter would silently never match them), and component_band bands are
# comparator strings ('<35' / '>=35'). Valid -> the audited doc.save recipe (Version diff). Invalid ->
# a named validation error, NO write. GOLDENS live in the config as a "goldens" array (attrs + expected
# finals per pipeline); the frontend preview gate computes them against a draft before save.
_KNOWN_STEP_TYPES = {
    "match_master_row", "apply_effective_multiplier", "scale", "roundup",
    "component", "component_ref", "component_band", "sum_components", "install_as_ratio",
    # EA-4a: the assembly engine's conduit-sizing step (component_ref is EXTENDED in place, so it stays
    # the same step type -- only circuit_fit is a new type).
    "circuit_fit",
    # EA-4c: the DB build-up install -- the sheet's exact IFERROR three-way (shell absent -> supply ratio;
    # shell in the install table -> table rate x mult; else fallback to the supply ratio). PASS-THROUGH:
    # no deep structural validation (the pure interpreter's Option-C degrades a malformed shape to the
    # honest `unsupported`); its @attr (db_shell_item) is already reference-guarded via the component_ref
    # supply steps that bind it.
    "lookup_or_ratio",
    # SLICE 2: computes a module count from a PARAMETERISED weighted sum over stated quantities and
    # resolves it against ladders derived FROM THE CATALOG (exact size, else the next higher one).
    # FULLY validated below -- every attribute id it names is reference-guarded, because an unguarded
    # typo would silently no-compute every row of the category rather than failing at save.
    "module_fit",
    # CIRCUIT LENGTH part 1: computes an ATTRIBUTE value (formula + source attrs + target attr all from
    # CONFIG) into the SELECTION, which is where circuit_fit's length_attr and a component's
    # {from_attr} quantity read -- ctx, where every other step writes, is invisible to both. FULLY
    # validated below, and BOTH its source attrs AND its result_attr are reference-guarded: a typo in
    # the target would silently never find a stated value to defer to, which is the quietest possible
    # way to get a wrong price.
    "derive_attribute",
    # SLICE 2b: resolves ONE string attribute -- a stated value if there is one, else a config
    # conversion table, else a config default. A CONVERSION (pin count -> pole, SWG -> mm) is
    # deterministic code under the owner's standing principle, never a prompt sentence. PASS-THROUGH:
    # no deep structural validation -- the pure interpreter's Option-C degrades a malformed shape to
    # the honest `unsupported`, and its attribute ids are ordinary selection reads rather than the
    # kind of silent-typo hazard module_fit's ladder binds carry.
    "map_attribute",
    # SLICE 2b: fits a stated NUMBER onto a ladder derived FROM THE CATALOG and binds the chosen
    # row's label -- module_fit's ladder half, generalised so slice 3's tray width and F-10's
    # converted thickness ride the same step. PASS-THROUGH for the same reason as map_attribute.
    "catalog_fit",
    # SLICE 12b(A): THE PRICING-INPUT READER. Loads one stored rate off a catalogue row into ctx WITHOUT
    # touching the `components` accumulator -- which is the whole reason it is not `component_ref`.
    # FULLY validated below: the three keys it needs are required, and the three it must never carry are
    # refused BY NAME, because each of them would silently change what the step means.
    "rate_ref",
}

# SLICE 12b(A): the step types that actually BIND a `<ident>_from_ctx` param. A `_from_ctx` on any other
# step type is refused by name -- the standing rule that the validator refuses a key the interpreter
# cannot run on that shape rather than implementing it. Keep this in step with the interpreter's arms.
_CTX_ARM_STEPS = {"scale", "component", "component_band", "install_as_ratio", "apply_effective_multiplier"}

# ELR-3a (owner R-9; ELR-R1 F2 option A): THE FOUR ASSEMBLY-STEP ARMS. A step that builds an assembly may read a
# Pricing Input IN PLACE OF one literal -- exactly these keys on exactly these step types, and nothing else (any other
# `_from_ctx` on them is still refused by name). Each REPLACES its literal, so a step carrying both is refused. Keep
# in step with the interpreter's `ASSEMBLY_CTX_ARMS`.
#   map_attribute    table_from_ctx {source value: ctx key} / default_from_ctx "ctx key"
#   derive_attribute constants_from_ctx {constant: ctx key}
#   circuit_fit      usable_from_ctx {conduit type: [ctx key per size]}
_ASSEMBLY_CTX_ARMS = {
    "map_attribute": {"table_from_ctx": "table", "default_from_ctx": "default"},
    "derive_attribute": {"constants_from_ctx": "constants"},
    "circuit_fit": {"usable_from_ctx": "usable"},
}

# The keys `rate_ref` must never carry. An input is a SCALAR, not a component: a `qty` would multiply it,
# `rate_stages` would re-scale it, and `none_skips` would turn a missing input into a silent zero -- each
# one changes the meaning of the step while still looking like valid config.
_RATE_REF_FORBIDDEN = ("qty", "rate_stages", "none_skips", "formula", "conditions", "params")
# TWO WAYS (2026-09-10): every key an attribute definition may carry. Measured against the 12 live
# configs and every asset on disk (16 keys in use) plus the frontend `AttributeDefinition` interface;
# `extract_as` is the seventeenth. A key absent from this set is REJECTED by `_validate_config` -- the
# guard that stops a misspelled `extract_as` shipping the closed-list behaviour silently.
_KNOWN_DEF_KEYS = {
    "id", "label", "type", "values", "values_from", "default", "note", "selector", "panel", "extract",
    "allow_none", "disables_when_none", "group_label", "conductor_floor", "absent_when_value",
    "absent_dependents",
    "extract_as",
    # CONDUIT TRADE SIZE (v63): the inch -> trade-size table the extraction corrector applies in code.
    "inch_trade_mm",
}

_KNOWN_CONFIG_KEYS = {
    "discipline", "category_id", "category_display", "pairing_rule",
    "attribute_definitions", "pipelines", "bcs_surfacing", "normalization_rule", "goldens",
    "item_kinds",  # EA-1c: the category's master-item kinds (Data-tab scoping); pass-through, not validated
    # EA-2 pass-through keys (stored VERBATIM, NOT structurally validated -- exactly like item_kinds).
    # An item-identity config carries identity_attribute_id + matching_mode + notes, and the helper
    # reads pipeline_labels; the RM-4b editor resubmits the WHOLE config, so these must be accepted or
    # editing/authoring an EA-2 config would be rejected as an unknown key.
    "identity_attribute_id", "matching_mode", "notes", "pipeline_labels",
    # EA-DIFF: synonyms = {attr_id: {variant: canonical}} (e.g. conduit_type GI->MS). Pass-through;
    # consumed by the extraction injection + coercion, never structurally validated here.
    "synonyms",
    # EA-4a: extraction_defaults = {attr_id: default | {default, text_overrides}}. Pass-through; consumed
    # by the extraction prompt injection (defaults + the raceway text-override), never validated here.
    "extraction_defaults",
    # EA-4a-r: extraction_none_guidance = optional per-config wording for the "None" (positive-absence)
    # prompt line. Pass-through; consumed by the extraction injection, never structurally validated here.
    "extraction_none_guidance",
    # EA-4d: composite_slots ({shell, repeatable {prefix,count,...}, fixed[]}) + decomposition_rules
    # ({curve, amp, partial_pricing}) drive the composite-decomposition extraction mode. Pass-through;
    # consumed by extraction.build_slot_spec + the decomposition prompt injection, never structurally
    # validated here (so a composite config round-trips through the RM-4b whole-config editor).
    "composite_slots", "decomposition_rules",
    # EA-4 ext-a: rules = [{id, label, applies_to, guidance}] -- owner-authored estimator guidance
    # injected into the extraction prompt for EVERY category (never gated on matching_mode) and
    # rendered read-only on the Derivation tab. Pass-through, exactly like item_kinds: stored
    # VERBATIM and never structurally validated here.
    #
    # THIS ENTRY IS LOAD-BEARING, not decorative. _validate_config REJECTS any unknown top-level
    # key, and RM-4b resubmits the WHOLE config -- so without "rules" here, adding the key would
    # make every subsequent whole-config save of that category fail. Since 2026-09-10 the LOADER runs
    # this validator too (`loader._validate_loaded_config`), so an unregistered key is now refused AT
    # IMPORT, by name -- before, it imported cleanly and only broke later, at the editor. Same trap the
    # EA-2 pass-through keys document; the fix is still "register the key here", just earlier.
    "rules",
    # SLICE 1c (2026-09-21, owner S-a..S-c): `attributes_from_spec: true` opts a category in to the SPEC
    # READER -- item_name + item_detail are the source of truth and every other attribute is READ from
    # them (services/boq_rate_master/spec_reader.py); the CSV omits the derived columns, the screen shows
    # them read-only, and the manual add/edit form runs the same reader. Pass-through here (allowlist
    # only, like item_kinds): the consumers branch on `spec_reader.spec_categories`, which reads the key
    # as `is True`, so a category WITHOUT it -- every Electrical category -- is byte-identical to before.
    "attributes_from_spec",
    # SLICE 2 (2026-09-22, owner P-a / P-b / P-c): a category with NOTHING TO PRICE declares its
    # message and its pending mark IN CONFIG, never in code (the HV-10 rule -- no category named
    # in code). `helper_message` is what the rate-helper panel and the calculator show instead of
    # the generic "coming soon" for a config that is not eligible for pricing; `pending_label` is
    # the mark shown on every empty / zero rate cell of a row in that category until a non-zero
    # rate is typed. Pass-through here (allowlist only, like item_kinds): the consumers are the
    # frontend `pricingSheetHelper.compute` and the pricing grid; a config WITHOUT them -- every
    # Electrical category, and HVAC ADP -- is byte-identical to before.
    "helper_message", "pending_label",
    # SLICE 3 (2026-09-22, owner Q-a / Q-b): `alias_of = {discipline, category_id}` -- this category's
    # rows RESOLVE to another discipline's config, items and catalogue at lookup time; NOTHING is ever
    # copied between disciplines (a copy would drift: production edits rates by CSV). Structurally
    # validated below (`_validate_alias_of`): an alias config holds NO pipelines and NO attribute
    # definitions of its own and may not point at itself. A chain (alias -> alias) cannot be seen
    # here (one config at a time) and is resolved ONE HOP ONLY by the consumers: the target's own
    # emptiness makes it ineligible, so the row shows the coming-soon card, never an error.
    "alias_of",
    # SLICE 4 (2026-09-23, owner W-a..W-e): `matching_mode: "item_list"` asks the model for a LIST of
    # items per row, each with its own attributes; `list_spec` declares the PER-ITEM attribute
    # definitions (types choice | number | text -- text keeps sizes and torques AS STATED, W-d), the
    # family attribute and the per-row-unit quantity attribute. Validated below (`_validate_list_spec`).
    # "None" on an allow_none item attribute means NOT MENTIONED (code applies the owner's default
    # later, W-c); an absent value means COULD NOT TELL (the row is not priced, W-b).
    "list_spec",
    # SLICE 12a (2026-09-26, owner I-2 / I-4 / I-6): `derived_rates` records, per (item_uid, rate_key),
    # that a cost comes from ANOTHER catalogue row -- GENERATED at mint from the config's own
    # `component_ref` steps (or, for a category with no pipelines, from the source workbook's own
    # formulas), FLATTENED to the ultimate base, and changed only by minting. `rate_composition`
    # declares how a category's stored cost PARTS make up its supply / install cost, so the rate
    # file's and the screen's row-level formula columns can show each step's own result. BOTH are
    # structurally validated below; ABSENT from a config means byte-identical to before slice 12a,
    # which is every Electrical category and every HVAC category but ADP and Insulation.
    "derived_rates", "rate_composition",
    # SLICE 12c FINISH (owner F5): `column_order` -- a category's own PRESENTATION order for the rate
    # file and the Rate Master screen. It exists because the only order lever before it was
    # `rate_composition`, which CARRIES PRICING MEANING (the formula renderer, `_composition_role` and, for
    # a pipeline-less category, the generated `derived_rates` all read it), so reordering columns
    # through it would reword the formula row -- the owner asked for the structure to vary per
    # category, and this is the lever that does only that. Validated by `_validate_column_order`.
    "column_order",
    # ELR-3a (owner R-9, Q5): `impact_examples` = [{id, name, source?, attrs, no_change_reason?}] -- the worked examples
    # the Pricing Input impact panel prices for an input that moves no SKU's own rate (point wiring's lengths and conduit
    # fills). Real stored row shapes; each attr must be one of the category's declared attributes. Validated by
    # `_validate_impact_examples`; absent from every other config, which is therefore byte-identical.
    "impact_examples",
    # VAV-2c1 (R6 b, owner 2026-11-22 12:47 "a"): a Pricing Inputs category's page shows each value's plain reading, from the live value
    "live_reading",
    # CAT-1 (CAT-D0 D3c; owner 2026-11-26 00:13 "ok for both"): the two DECLARATIONS the catalogue-list rebuild reads
    # (`catalogue_lists.py`), each {question id: [values]}. `unstocked_answers` = a value OFFERED although no SKU stocks it, so the
    # row refuses by name (Valve Package `operation` "On-Off", VP-1); `catalogue_excludes` = a SKU value NEVER offered (a SKU-side
    # placeholder such as Electrical colour "NA"). Validated by `_validate_catalogue_declarations`; the reference gate checks each
    # declaration against the catalogue (an unstocked answer a SKU does stock is refused).
    "unstocked_answers", "catalogue_excludes",
    # BCS-2 (owner 2026-11-21 / 22): `bcs_default_margin` = {entries: [{components?, when?, ref, field}]} -- which Pricing Input
    # the category's supply margin is READ from (never a number); `summary_inputs` = [input id] -- inputs only the BoQ summary
    # reads (the Rs 42 per sq ft). Shape: `_validate_bcs_keys`; the inputs themselves: `bcs_problems`.
    "bcs_default_margin", "summary_inputs",
    # CAT-3b (QR-BUSBAR (a), chat-Claude 2026-11-29 12:40; owner R1 26 Nov 01:16): an ATTRIBUTE-mode config's code targets --
    # CAT-2's `list_spec.code_targets` shape one level up ({role: {attr, value | values}}), for a config with no list_spec
    # (the earthing rules-page "Bus bar" target). Pass-through here; the reference gate checks its shape and that a SKU of
    # the config carries each value (STRICT, `catalogue_gate.code_target_refs`).
    "code_targets",
    # SLICE 12d-2 (owner S1, 2026-10-07): `calculator_only` is RETIRED. It was the 12c FINISH / FA7
    # temporary calculator admission (one category, one slice), with a declared removal condition --
    # "the slice that makes the category fully eligible REMOVES this key in the same change, so there
    # is never a second on/off switch". That slice is 12d-2: Insulation is eligible through the ONE
    # generic predicate (`extraction.has_runnable_pricing_rules`), the key is NOT in this allowlist
    # any more, so a config still carrying it is refused as an unknown top-level key. The frozen
    # historical assets v18..v28 do carry it and are therefore refused by this validator -- that is
    # the honest state of a retired key, and the tests pin it from both sides.
    #
    # VRF-4 (owner Q1 A, 2026-11-03: "removed at VRF-4"; D-10 "VRF goes live on BoQ rows at VRF-4"): VRF-2a's temporary
    # re-admission for hvac_vrf is REMOVED with the key -- the allowlist entry, `_CALCULATOR_ONLY_CATEGORIES` and
    # `_validate_calculator_only` are gone, so the frozen v56..v59 hvac_vrf configs are refused by name as v18..v28 are.
    # VAV-2b2 (R1, owner 2026-11-19 02:55 "optiom a": "removed in VAV-2b"): VAV-1's re-admission of `calculator_only` for
    # hvac_vav_box is REMOVED with the key -- the VRF-4 state again: refused by name on every category, the frozen v76 - v80 files included.
}


_LIST_MODE = "item_list"
_LIST_DEF_TYPES = ("choice", "number", "text")
_LIST_DEF_KEYS = {"id", "label", "type", "values", "allow_none", "note", "values_by_family"}


def _validate_list_spec(cfg):
    """SLICE 4: the shape of `list_spec` and its coupling to the item_list mode. Absent key and a mode
    other than item_list => nothing to check (byte-identical to before)."""
    mode = cfg.get("matching_mode")
    if "list_spec" not in cfg and mode != _LIST_MODE:
        return
    if mode != _LIST_MODE:
        _vthrow("list_spec is only meaningful with matching_mode 'item_list'.")
    spec = cfg.get("list_spec")
    if not isinstance(spec, dict):
        _vthrow("matching_mode 'item_list' needs a list_spec object.")
    # DU-1 Part B: `borrowers_ask_offered_only` -- a borrowed category (Misc) whose borrowers' sections ask the model only for the
    # families THAT section offers (build_items_spec); ABSENT => every borrower asks the category's whole family question, as before
    # CAT-2 (owner 2026-11-26 00:10 / 01:16, R1; ANSWER to CAT2-4 QR-FORM): `code_targets` -- the catalogue values code rules pick as ONE
    # target, by role (catalogue_gate.code_target_refs checks each against the catalogue at load). OPTIONAL; ABSENT => those rules do not fire
    unknown = set(spec.keys()) - {"attribute_definitions", "family_attribute_id", "qty_attribute_id", "second_opinion", "pricing",
                                  SECTIONS_KEY, "borrowers_ask_offered_only", "code_targets"}
    if unknown:
        _vthrow(f"list_spec: unknown key(s): {', '.join(sorted(unknown))}.")
    if "code_targets" in spec:
        _validate_code_targets(spec["code_targets"], spec)
    if "second_opinion" in spec and not isinstance(spec["second_opinion"], bool):
        _vthrow("list_spec.second_opinion must be true or false.")   # CHECK 2 switch (owner 2026-09-23)
    if "borrowers_ask_offered_only" in spec and spec["borrowers_ask_offered_only"] is not True:
        _vthrow("list_spec.borrowers_ask_offered_only must be exactly true, or be omitted.")
    defs = spec.get("attribute_definitions")
    if not isinstance(defs, list) or not defs:
        _vthrow("list_spec.attribute_definitions must be a non-empty list.")
    by_id = {}
    for i, d in enumerate(defs):
        if not isinstance(d, dict):
            _vthrow(f"list_spec.attribute_definitions[{i}] must be an object.")
        did = d.get("id")
        if not isinstance(did, str) or not did.strip():
            _vthrow(f"list_spec.attribute_definitions[{i}] needs a non-empty string id.")
        if did in by_id:
            _vthrow(f"list_spec: duplicate item attribute id '{did}'.")
        unknown_def = set(d.keys()) - _LIST_DEF_KEYS
        if unknown_def:
            _vthrow(f"list_spec item attribute '{did}': unknown key(s) {', '.join(sorted(unknown_def))}.")
        # VRF-8 (R-D13): a REQUIRED question is a choice answered on every item (never left out; a reply that leaves it out is
        # asked once more -- extraction.rows_missing_required)
        if "required" in d and (d["required"] is not True or d.get("type") != "choice"):
            _vthrow(f"list_spec item attribute '{did}': required must be true, on a choice question.")
        if not isinstance(d.get("label"), str) or not d.get("label"):
            _vthrow(f"list_spec item attribute '{did}' needs a label.")
        if d.get("type") not in _LIST_DEF_TYPES:
            _vthrow(f"list_spec item attribute '{did}': type must be one of {', '.join(_LIST_DEF_TYPES)}.")
        if d["type"] == "choice":
            vals = d.get("values")
            if not isinstance(vals, list) or not vals or not all(isinstance(v, str) and v.strip() for v in vals):
                _vthrow(f"list_spec item attribute '{did}': a choice needs a non-empty list of string values.")
        elif "values" in d:
            _vthrow(f"list_spec item attribute '{did}': only a choice carries values.")
        if "allow_none" in d and not isinstance(d["allow_none"], bool):
            _vthrow(f"list_spec item attribute '{did}': allow_none must be true or false.")
        if "values_by_family" in d and d.get("type") != "choice":
            _vthrow(f"list_spec item attribute '{did}': only a choice carries values_by_family.")
        by_id[did] = d
    # the family reference is REQUIRED; the qty reference is OPTIONAL (owner ruling D, 2026-09-23: unit
    # rates -- code uses 1, the user changes it in the panel -- so a spec need not ask for a quantity)
    for key, want, required in (("family_attribute_id", "choice", True), ("qty_attribute_id", "number", False)):
        ref = spec.get(key)
        if ref is None and not required:
            continue
        if not isinstance(ref, str) or ref not in by_id:
            _vthrow(f"list_spec.{key} must name one of the item attribute definitions.")
        if by_id[ref]["type"] != want:
            _vthrow(f"list_spec.{key} must name a {want} attribute.")
    # values_by_family (owner design fix, 2026-09-23): a per-family CHOICE list -- every key names one of
    # the family attribute's values, every listed value is one of the def's own values (the union), so the
    # sheet's ladder distinction (fire damper with sleeve / without sleeve / motorised / UL) survives as a
    # closed pick and never as free text
    family_vals = set(by_id[spec["family_attribute_id"]].get("values") or [])
    for did, d in by_id.items():
        vbf = d.get("values_by_family")
        if vbf is None:
            continue
        if not isinstance(vbf, dict) or not vbf:
            _vthrow(f"list_spec item attribute '{did}': values_by_family must be a non-empty object.")
        for fam, vals in vbf.items():
            if fam not in family_vals:
                _vthrow(f"list_spec item attribute '{did}': values_by_family key '{fam}' is not a family value.")
            if not isinstance(vals, list) or not vals or not all(isinstance(v, str) and v in d["values"] for v in vals):
                _vthrow(f"list_spec item attribute '{did}': values_by_family['{fam}'] must list values from the attribute's own values.")
    # SLICE 5 (2026-09-24, owner R1-R21): the item-list PRICING block, validated in its own namespace below
    if "pricing" in spec:
        _validate_list_pricing(spec, by_id, family_vals, cfg)
    # SLICE 12e-3a (owner D1, 2026-10-08): the declared sections of a row -- the config's own items and the
    # sections that DELEGATE to another category. Shape only here; the cross-category half needs the other
    # configs and the items (`validate_delegated_sections`, run by the import and by the editor's save).
    if SECTIONS_KEY in spec:
        _validate_list_sections(spec, by_id, cfg)


# ---------------------------------------------------------------------------------------------------------
# SLICE 12e-3a (owner D1 / D1a / D3 / 13:40 / 13:42, 2026-10-11) -- `list_spec.sections`.
#
# A row of this category is made of SECTIONS. Exactly one entry is the config's OWN items (no `category_id`:
# the pipes of a Piping row); every other entry DELEGATES to another item-list category -- the panel prices
# that section through the delegated category's OWN config, catalogue and Pricing Inputs, with no copy of any
# rule. A delegated section behaves as its category does, except for the two things declared here:
#   `include_when {attr, equals}`  a per-item Yes / No attribute of THIS config that opens the section under
#                                  its item (the key name `popup_boxes.has_modules` already uses); `absent`
#                                  is the value and the line shown when nothing was read;
#   `mirror {from, to, tag, line}` one number of the item (`from`, a `pricing.numbers` key here) pre-fills a
#                                  number reader of the delegated category (`to`) until the pricer edits it.
# `families` is the closed list of the delegated category's families the section offers; `unit_class` is the
# unit class of THIS config the section prices in.
# ---------------------------------------------------------------------------------------------------------
SECTIONS_KEY = "sections"
_SECTION_OWN_KEYS = {"id", "label", "add_label"}
_SECTION_DELEGATED_KEYS = _SECTION_OWN_KEYS | {"category_id", "unit_class", "families", "include_when", "absent", "mirror",
                                                # DU-1 (DR5): on an owner row of these unit classes the section prices per its unit x the item's area
                                                "area_basis",
                                                # DU-2 (P0 defect, R-PAINT): the family question's note this borrower asks with (Misc's own note is
                                                # the Valve Package's) -- read only where the borrowed config declares borrowers_ask_offered_only
                                                "family_note",
                                                # VAV-2a (B7, owner 2026-11-18 22:35 / 22:38): a number attribute of THIS config the model answers on
                                                # the section's own item -- that line's quantity per row unit (the borrowed category may have no count)
                                                "qty_attr"}
_SECTION_INCLUDE_KEYS = {"attr", "equals"}
_SECTION_ABSENT_KEYS = {"value", "line"}
_SECTION_MIRROR_KEYS = {"from", "to", "tag", "line"}


def _nonblank(v):
    return isinstance(v, str) and bool(v.strip())


def _validate_list_sections(spec, by_id, cfg):
    """The SHAPE of `list_spec.sections` -- everything that can be decided from this one config."""
    loc = "list_spec.sections"
    secs = spec.get(SECTIONS_KEY)
    if not isinstance(secs, list) or not secs:
        _vthrow(f"{loc} must be a non-empty list.")
    pr = spec.get("pricing")
    if not isinstance(pr, dict):
        _vthrow(f"{loc} needs list_spec.pricing (a section is priced).")
    own_cat = (cfg.get("category_id") or "").strip()
    priced = set(pr.get("match_attrs") or []) | set(pr.get("choice_attrs") or []) | set(pr.get("numbers") or {})
    seen, own = set(), 0
    for i, s in enumerate(secs):
        sloc = f"{loc}[{i}]"
        if not isinstance(s, dict):
            _vthrow(f"{sloc} must be an object.")
        delegated = "category_id" in s
        unk = set(s.keys()) - (_SECTION_DELEGATED_KEYS if delegated else _SECTION_OWN_KEYS)
        if delegated and "area_basis" in s:
            _validate_area_basis(s["area_basis"], f"list_spec.sections[{s.get('id')}].area_basis", pr if isinstance(pr, dict) else {})
        if unk:
            _vthrow(f"{sloc}: unknown key(s): {', '.join(sorted(unk))}.")
        for k in ("id", "label", "add_label"):
            if not _nonblank(s.get(k)):
                _vthrow(f"{sloc} needs a non-empty string '{k}'.")
        if s["id"] in seen:
            _vthrow(f"{loc}: duplicate section id '{s['id']}'.")
        seen.add(s["id"])
        if not delegated:
            own += 1
            continue
        if not _nonblank(s.get("category_id")):
            _vthrow(f"{sloc}.category_id must be a non-empty string.")
        if s["category_id"].strip() == own_cat:
            _vthrow(f"{sloc}.category_id may not name the config itself.")
        if s.get("unit_class") not in (pr.get("unit_classes") or {}):
            _vthrow(f"{sloc}.unit_class must name one of this config's unit_classes.")
        fams = s.get("families")
        if not isinstance(fams, list) or not fams or not all(_nonblank(f) for f in fams) or len(set(fams)) != len(fams):
            _vthrow(f"{sloc}.families must be a non-empty list of distinct family names.")
        if "family_note" in s and not _nonblank(s.get("family_note")):
            _vthrow(f"{sloc}.family_note must be a non-empty string.")
        inc = s.get("include_when")
        if inc is None and "absent" in s:
            _vthrow(f"{sloc}.absent is only meaningful with include_when.")
        if inc is not None:
            if not isinstance(inc, dict) or set(inc.keys()) != _SECTION_INCLUDE_KEYS:
                _vthrow(f"{sloc}.include_when needs exactly attr and equals.")
            d = by_id.get(inc["attr"])
            if d is None or d.get("type") != "choice" or len(d.get("values") or []) != 2:
                _vthrow(f"{sloc}.include_when.attr must name a two-value choice item attribute of this config.")
            if inc["attr"] == spec.get("family_attribute_id") or inc["attr"] in priced:
                _vthrow(f"{sloc}.include_when.attr '{inc['attr']}' is read by the pricing; the toggle must be its own attribute.")
            if inc["equals"] not in d["values"]:
                _vthrow(f"{sloc}.include_when.equals '{inc['equals']}' is not a value of '{inc['attr']}'.")
            ab = s.get("absent")
            if not isinstance(ab, dict) or set(ab.keys()) != _SECTION_ABSENT_KEYS:
                _vthrow(f"{sloc}.absent needs exactly value and line (what the toggle shows when nothing was read).")
            if ab["value"] not in d["values"] or ab["value"] == inc["equals"]:
                _vthrow(f"{sloc}.absent.value must be the value of '{inc['attr']}' that does NOT open the section.")
            if not _nonblank(ab.get("line")):
                _vthrow(f"{sloc}.absent.line must be a non-empty sentence.")
        if "qty_attr" in s:
            qd = by_id.get(s.get("qty_attr")) if isinstance(s.get("qty_attr"), str) else None
            if qd is None or qd.get("type") != "number":
                _vthrow(f"{sloc}.qty_attr must name a number attribute of this config's list_spec.")
        mir = s.get("mirror")
        if mir is not None:
            if not isinstance(mir, dict) or set(mir.keys()) != _SECTION_MIRROR_KEYS:
                _vthrow(f"{sloc}.mirror needs exactly from, to, tag and line.")
            if mir["from"] not in (pr.get("numbers") or {}):
                _vthrow(f"{sloc}.mirror.from '{mir['from']}' is not one of this config's number readers.")
            if not _nonblank(mir.get("to")) or not _nonblank(mir.get("tag")):
                _vthrow(f"{sloc}.mirror needs a non-empty 'to' and 'tag'.")
            if not _nonblank(mir.get("line")) or "{chosen}" not in mir["line"] or "{pipe}" not in mir["line"]:
                _vthrow(f"{sloc}.mirror.line must be a sentence naming {{chosen}} and {{pipe}}.")
    if own != 1:
        _vthrow(f"{loc} needs exactly one section without category_id (the config's own items); found {own}.")


def _validate_area_basis(ab, loc, pr):
    """DU-1 (DR5) -- a section's `area_basis`: {owner unit class: {unit, missing, options: [{needs (number readers of the owner),
    formula (an expression over them), line}]}}."""
    if not isinstance(ab, dict) or not ab:
        _vthrow(f"{loc} must be a non-empty object.")
    for cls, b in ab.items():
        if cls not in (pr.get("unit_classes") or {}):
            _vthrow(f"{loc}['{cls}']: not a unit class of this config.")
        if not isinstance(b, dict) or set(b) != {"unit", "missing", "options"} or not _nonempty_str(b.get("unit")) or not _nonempty_str(b.get("missing")):
            _vthrow(f"{loc}['{cls}'] needs exactly unit, missing and options.")
        if not isinstance(b["options"], list) or not b["options"]:
            _vthrow(f"{loc}['{cls}'].options must be a non-empty list.")
        for i, o in enumerate(b["options"]):
            oloc = f"{loc}['{cls}'].options[{i}]"
            if not isinstance(o, dict) or set(o) != {"needs", "formula", "line"} or not isinstance(o["needs"], list) or not o["needs"] \
                    or not all(n in (pr.get("numbers") or {}) for n in o["needs"]) or not _nonempty_str(o["formula"]) or not _nonempty_str(o["line"]):
                _vthrow(f"{oloc} needs exactly needs (number readers), formula and line.")


def _section_unit_spellings(pricing, unit_class):
    return {_norm_unit_spelling(u) for u in ((pricing.get("unit_classes") or {}).get(unit_class) or [])}


def delegated_section_problems(configs, items):
    """SLICE 12e-3a -- the CROSS-CATEGORY half of `list_spec.sections`, PURE: `configs` is every config the
    check may resolve a section against, `items` every item it may count (each {kind, unit, attributes}).
    Returns the list of plain-English problems (empty = fine). A delegated section must name a category that
    exists, is an item-list config with pricing rules, is not the owner and does not keep its family in the
    owner's family attribute (an answer's items are told apart by that attribute); every family it offers must
    be priceable in the section's unit class THERE and stocked there; `mirror.to` must be one of its number
    readers."""
    by_cat = {}
    for c in configs or []:
        if isinstance(c, dict) and _nonblank(c.get("category_id")):
            by_cat[(str(c.get("discipline") or "").strip(), c["category_id"].strip())] = c
    out = []
    for c in configs or []:
        spec = c.get("list_spec") if isinstance(c, dict) else None
        if not isinstance(spec, dict) or not isinstance(spec.get(SECTIONS_KEY), list):
            continue
        disc, own_cat = str(c.get("discipline") or "").strip(), str(c.get("category_id") or "").strip()
        own_pr = spec.get("pricing") or {}
        for s in spec[SECTIONS_KEY]:
            if not isinstance(s, dict) or "category_id" not in s:
                continue
            where = f"{own_cat}: section '{s.get('id')}'"
            target = str(s.get("category_id") or "").strip()
            t = by_cat.get((disc, target))
            if t is None:
                out.append(f"{where} names category '{target}', which does not exist in {disc or 'this discipline'}.")
                continue
            tspec = t.get("list_spec")
            tpr = tspec.get("pricing") if isinstance(tspec, dict) else None
            if t.get("matching_mode") != _LIST_MODE or not isinstance(tpr, dict):
                out.append(f"{where} names category '{target}', which is not an item-list category with pricing rules.")
                continue
            if tspec.get("family_attribute_id") == spec.get("family_attribute_id"):
                out.append(f"{where}: '{target}' keeps its family in '{tspec.get('family_attribute_id')}', the same attribute "
                           f"as {own_cat}; the two kinds of item could not be told apart.")
            # the unit class is read through the OWNER's spellings: the section prices in the owner row's unit
            want = _section_unit_spellings(own_pr, s.get("unit_class"))
            t_classes = [k for k in (tpr.get("unit_classes") or {}) if _section_unit_spellings(tpr, k) & want]
            fam_attr = tspec.get("family_attribute_id")
            for fam in s.get("families") or []:
                fd = (tpr.get("families") or {}).get(fam)
                if not isinstance(fd, dict):
                    out.append(f"{where} offers '{fam}', which is not a priceable family of '{target}'.")
                    continue
                cls = [k for k in t_classes if k in (fd.get("units") or {})]
                if not cls:
                    out.append(f"{where} offers '{fam}', which '{target}' does not price per {s.get('unit_class')}.")
                    continue
                spell = set().union(*[_section_unit_spellings(tpr, k) for k in cls])
                stocked = any(
                    isinstance(it, dict) and it.get("kind") in _pricing_kinds(tpr)
                    and (it.get("attributes") or {}).get(fam_attr) == fam
                    and _norm_unit_spelling(it.get("unit")) in spell
                    for it in items or [])
                if not stocked:
                    out.append(f"{where} offers '{fam}', which has no active SKU per {s.get('unit_class')} in '{target}'.")
            mir = s.get("mirror")
            if isinstance(mir, dict) and mir.get("to") not in (tpr.get("numbers") or {}):
                out.append(f"{where}: mirror.to '{mir.get('to')}' is not one of the number readers of '{target}'.")
    return out


def _active_section_configs(discipline, exclude_categories=()):
    """The ACTIVE configs of a discipline, minus the categories the caller is about to replace."""
    out = []
    for row in frappe.get_all("BoQ Rate Category Config", filters={"discipline": discipline, "active": 1},
                              fields=["category_id", "config"]):
        if (row.category_id or "").strip() in exclude_categories:
            continue
        cfg = frappe.parse_json(row.config) if isinstance(row.config, str) else row.config
        if isinstance(cfg, dict):
            out.append(cfg)
    return out


def _active_section_items(discipline, kinds):
    """The ACTIVE items of the given kinds, as {kind, unit, attributes}."""
    out = []
    if not kinds:
        return out
    for row in frappe.get_all("BoQ Rate Master Item",
                              filters={"discipline": discipline, "active": 1, "kind": ["in", sorted(kinds)]},
                              fields=["kind", "unit", "attributes", "item_uid"]):
        attrs = frappe.parse_json(row.attributes) if isinstance(row.attributes, str) else row.attributes
        # CAT-1: item_uid carried, so a share part named by item_uid resolves against the standing catalogue too
        out.append({"kind": row.kind, "unit": row.unit, "attributes": attrs or {}, "item_uid": row.item_uid})
    return out


def validate_catalogue_references(configs, items, discipline, label="Rate master import refused",
                                  retired_kinds=(), retired_category_ids=()):
    """CAT-1 THE REFERENCE GATE (CAT-D0 D5 G1, CAT-D1 E6 G-REF; owner 2026-11-26 00:06 / 00:10: "a rate-file load is REFUSED if
    any reference names a missing item, with the place named"). Called by both loader paths BEFORE the first write (every mint's
    own load runs it), next to `validate_delegated_sections`.

    Checks the catalogue AS IT WILL STAND: the payload's configs and items, plus every active config / item of the discipline
    outside the payload's scope and not retired -- so a load that drops the last SKU another config points at is refused too.
    The rules and the reference-key registry live in `catalogue_gate.reference_problems` / `REFERENCE_KEYS`. Raises
    frappe.ValidationError listing EVERY refusal as `<config> > <key path> <what is missing>`; returns the INFO lines (a stocked
    value a list does not name; a pinned golden / impact example naming an unstocked value - listed, never refused)."""
    from nirmaan_stack.services.boq_rate_master import catalogue_gate

    payload_items = []
    for it in items or []:
        if isinstance(it, dict):
            payload_items.append({"kind": (it.get("kind") or "").strip(), "brand": it.get("brand"), "unit": it.get("unit"),
                                  "item_uid": it.get("item_uid"), "attributes": it.get("attributes") or {}, "active": 1,
                                  # CAT-3 K3b: a {{note:<item_uid>}} reference resolves against the row's note -- carry it
                                  "item_notes": it.get("item_notes")})
    payload_kinds = {i["kind"] for i in payload_items} | set(retired_kinds or ())
    payload_cats = {(c.get("category_id") or "").strip() for c in configs if isinstance(c, dict)} | set(retired_category_ids or ())
    standing_items = payload_items + [
        {"kind": r.kind, "brand": r.brand, "unit": r.unit, "item_uid": r.item_uid, "active": 1, "item_notes": r.item_notes,
         "attributes": (frappe.parse_json(r.attributes) if isinstance(r.attributes, str) else r.attributes) or {}}
        for r in frappe.get_all("BoQ Rate Master Item", filters={"discipline": discipline, "active": 1},
                                fields=["kind", "brand", "unit", "item_uid", "attributes", "item_notes"])
        if (r.kind or "").strip() not in payload_kinds]
    standing_configs = [c for c in configs if isinstance(c, dict)] + _active_section_configs(discipline, payload_cats)
    problems = catalogue_gate.reference_problems(standing_configs, standing_items, discipline=discipline)
    refusals = [catalogue_gate.format_problem(p) for p in problems if p["severity"] == catalogue_gate.REFUSE]
    if refusals:
        shown = refusals[:40]
        more = f"\n... and {len(refusals) - len(shown)} more" if len(refusals) > len(shown) else ""
        frappe.throw(f"{label}: {len(refusals)} catalogue reference(s) do not resolve:\n" + "\n".join(shown) + more,
                     frappe.ValidationError, title="Catalogue reference refused")
    infos = [catalogue_gate.format_problem(p) for p in problems if p["severity"] == catalogue_gate.INFO]
    # G-PROSE at import: a NEW typed mention of a multi-word catalogue value in the payload's wording is LISTED (the suite fails it)
    import json as _json
    import os as _os
    try:
        with open(_os.path.join(_os.path.dirname(catalogue_gate.__file__), catalogue_gate.PROSE_ALLOWLIST), encoding="utf-8") as fh:
            frozen = (_json.load(fh) or {}).get("paths") or {}
    except (OSError, ValueError):
        frozen = {}
    found = catalogue_gate.prose_mentions([c for c in configs if isinstance(c, dict)], standing_items)
    infos += [f"INFO: G-PROSE {line}" for line in catalogue_gate.prose_drift(found, {k: v for k, v in frozen.items() if k in found})
              if "a new mention" in line]
    return infos


def validate_delegated_sections(configs, items=None, label="config"):
    """SLICE 12e-3a (owner 2026-10-11: 'Add loader.py to scope'; the config editor's save also runs it) -- THE
    ONE CALL. `configs` is what is about to be written (a whole asset payload's configs, or the one config the
    editor saves) and `items` the items written with it (None = none: the editor writes no item). Everything
    else the check needs -- the discipline's other active configs and their items -- is read from the database,
    so a section is checked against the catalogue AS IT WILL STAND after the write, and a write that would
    break ANOTHER config's section (the delegated category losing a family) is refused too. Raises on the
    first problem, BEFORE the caller writes anything. A discipline in which no config declares a section reads
    its active configs once and stops there."""
    configs = [c for c in (configs or []) if isinstance(c, dict)]
    # VRF-3b: a config declaring `extras` delegates too (its copper / insulation targets and its Pricing Inputs)
    declares = lambda c: isinstance(c.get("list_spec"), dict) and (
        SECTIONS_KEY in c["list_spec"] or "extras" in ((c["list_spec"].get("pricing") or {}) if isinstance(c["list_spec"].get("pricing"), dict) else {}))
    kinds_of = lambda cs: {k for c in cs for k in (c.get("item_kinds") or []) if isinstance(k, str)}
    for disc in sorted({str(c.get("discipline") or "").strip() for c in configs}):
        mine = [c for c in configs if str(c.get("discipline") or "").strip() == disc]
        others = _active_section_configs(disc, exclude_categories={str(c.get("category_id") or "").strip() for c in mine})
        # BCS-2: the cost-margin references and the BoQ-summary inputs of what is being WRITTEN resolve to active inputs
        bcs_mine = [c for c in mine if c.get("bcs_default_margin") is not None or c.get("summary_inputs") is not None]
        if bcs_mine:
            kinds = {e["ref"]["kind"] for c in bcs_mine for e in ((c.get("bcs_default_margin") or {}).get("entries") or [])} | {
                k for c in bcs_mine for k in (c.get("item_kinds") or []) if isinstance(k, str) and k.endswith("_pricing_input")}
            bcs_found = bcs_problems(bcs_mine, _bcs_input_rates(disc, items, kinds))
            if bcs_found:
                frappe.throw(f"{label}: {bcs_found[0]} Nothing was written.", title="Invalid config")
        if not any(declares(c) for c in mine + others):
            continue
        if items is None:
            # a config-only write (the editor): the catalogue's items stand, this config's kinds included
            pool = _active_section_items(disc, kinds_of(mine + others))
        else:
            # an import: the kinds it carries are REPLACED by its own items; every other kind stands
            pool = [it for it in items if isinstance(it, dict)] + _active_section_items(disc, kinds_of(others) - kinds_of(mine))
        problems = delegated_section_problems(mine + others, pool) + extras_problems(
            mine + others, pool, only={str(c.get("category_id") or "").strip() for c in mine})
        if problems:
            frappe.throw(f"{label}: {problems[0]} Nothing was written.", title="Invalid config")


# SLICE 5 -- the keys `list_spec.pricing` may carry. The block is DATA the frontend `itemListPricing` module
# executes; a misspelled key here would ship a silently inert rule, so the allowlists are closed (the
# `_KNOWN_DEF_KEYS` precedent).
_PRICING_KEYS = {"kind", "unit_class_attr", "unit_classes", "unit_words", "unit_factors", "family_alias",
                 "no_sku_families", "defaults",
                 "derive_when_none", "override_when", "numbers", "ladders", "match_attrs", "choice_attrs",
                 "reason_names", "families", "panel_controls", "second_key",
                 # SLICE 12c: the two blocks `ladderResolution.ts` reads. Each arrives WITH its shape
                 # check below -- a key this allowlist admits but nothing validates is the
                 # "validates but never executes" failure, and it is the whole reason this file exists.
                 "size_match", "compose", "label_attr", "number_defaults", "typed_cladding",
                 # SLICE 12c FINISH (owner FA8): one plain-English line per TYPED field saying what
                 # to enter. REQUIRED wherever `panel_controls` admits typing -- see
                 # the `panel_notes` shape check in `_validate_list_pricing`.
                 "panel_notes",
                 # SLICE 12d-1a (owner R2): the family a row with NO material answer prices as, by
                 # row kind -- unit class, then the declared words in the row or its headings.
                 # Arrives WITH its shape check (`_validate_family_when_none`), as every key must.
                 "family_when_none",
                 # SLICE 12d-1a (owner R4): a STATED value that prices as another value of its
                 # attribute for named families, or refuses -- foil on a pipe is 26G, foil on an
                 # acoustic row refuses. Arrives WITH its shape check (`_validate_value_map`).
                 "value_map",
                 # SLICE 12d-1a (owner R7): item attributes the panel shows READ-ONLY (a brand) --
                 # text definitions NO pricing rule reads. Arrives WITH its check (`_validate_panel_readonly`).
                 "panel_readonly",
                 # SLICE 12d-1b (owner T5): the text item attribute carrying the material AS WRITTEN, which a
                 # no_sku_families refusal names. Arrives WITH its check below.
                 "no_sku_named_by",
                 # ADP-5c (owner 2026-10-23 12:07 / 12:08): `existing_work` -- a row whose OWN text removes, refixes or
                 # shifts EXISTING work prices its matched SKU at supply 0 and the install times a factor. The phrases
                 # live here, no family or word in code. Arrives WITH `_validate_existing_work`.
                 "existing_work",
                 # SLICE 12d-4a (owner D3): a value NAMED in the row's own text but answered "not mentioned"
                 # refuses -- the words in config, no category in code. Arrives WITH `_validate_named_in_row`.
                 "named_in_row",
                 # SLICE 12d-4a (owner D7): unstocked materials refuse BY NAME whatever family the model picked.
                 # Arrives WITH `_validate_unstocked_materials`.
                 "unstocked_materials",
                 # SLICE 12d-4a (owner D9b): a value not offered on rows of one UNIT CLASS (glass cloth on sheet
                 # insulation) refuses with the ruled sentence. Arrives WITH `_validate_refuse_on_unit_class`.
                 "refuse_on_unit_class",
                 # SLICE 12d-4a (owner D8): a working LINE generated from a copied text ("BoQ says 32 kg/m3 ->
                 # priced as the 48 kg/m3 board"). Display only. Arrives WITH `_validate_read_notes`.
                 "read_notes",
                 # SLICE 12e-2 (owner Q16 / Q15 / Q18, 2026-10-10): `family_text` -- how a family answer WRITTEN
                 # AS THE BoQ WRITES IT (typed through "Other...", or the 12e-4 model path) is read: a `map`
                 # (GI -> MS, uPVC / HDPE -> PVC, each with the "priced as" line), a `refuse` list (SS refuses
                 # with its own sentence), the `line` template, and an optional `from_row` rule (one type named
                 # in the row prices as it; two different types with none chosen refuse). Arrives WITH
                 # `_validate_family_text`. ABSENT => a family answer is read exactly as before.
                 "family_text",
                 # SLICE 12e-2 (owner Q19 / C2): `unit_refusal` -- the sentence a unit that is NOT one of the
                 # category's unit classes refuses with ("unit '{unit}' is not a length unit"). ABSENT => the
                 # R12 sentence every other category has always given.
                 "unit_refusal",
                 # SLICE 12e-2 (owner Q10): `panel_optional` -- text item definitions the panel shows as an
                 # OPTIONAL typed box (a class / wall thickness) that NO pricing rule reads; a `read_notes` line
                 # may quote it. The `panel_readonly` shape with a box. Arrives WITH its check below.
                 "panel_optional",
                 # SLICE 12e-5b (owner R2, 2026-10-15): `choice_text` -- an UNANSWERED choice the BoQ names in a word
                 # the catalogue does not stock ("26 G GI cladding", copied into a text definition as written) prices
                 # as the stocked option of its gauge, with the amber line; an unlisted gauge refuses. Arrives WITH
                 # `_validate_choice_text`. ABSENT => an unanswered choice is read exactly as before.
                 "choice_text",
                 # SLICE 12e-5b (owner R5): `material_text` -- a no-SKU family answer whose material AS WRITTEN names a
                 # material the catalogue prices as one of its families (closed cell polyethylene -> nitrile, by unit
                 # class). Arrives WITH `_validate_material_text`. ABSENT => the no-SKU refusal stands.
                 "material_text",
                 # ADP-5a (owner 2026-10-22 10:45 / 10:48 / 10:49, SCOPE-5a-1): `family_merge` -- an item of one family
                 # prices as ONE item of another where the row also carries an item of a family it absorbs, or its
                 # text names the pair (a spigot with a butterfly damper). Arrives WITH `_validate_family_merge`.
                 # ABSENT => every item prices as its own family, exactly as before.
                 "family_merge",
                 # ADP-5d (owner R6b; Q1 (B) 2026-10-24): `stream_heading_default` -- where the heading directly above
                 # names supply and return air and the row names neither stream and no damper, the model's damper answer
                 # is set aside for the family's ruled default. Arrives WITH `_validate_stream_heading_default`.
                 "stream_heading_default",
                 # ADP-5d (owner R9 / R13; Q4): `text_notes` -- a working line drawn from the ROW'S TEXT (the `read_notes`
                 # shape, the text in place of a model attribute). Arrives WITH `_validate_text_notes`.
                 "text_notes",
                 # ADP-5d (owner R4; Q3): `companion_items` -- an item code adds beside a named one (the return air
                 # baffle's grille), priced on its own unit path. Arrives WITH `_validate_companion_items`.
                 "companion_items"}
_PRICING_STREAM_HEADING_KEYS = {"attr", "streams_attr", "families", "words", "line", "rule"}
# VP-4 (T2, owner QR-1 Q2 (a)): `unless` -- the line is NOT shown on an item whose raw answer for `attr` is `equals` (unless, with
# `own_words`, the row's own words match the pattern)
_PRICING_TEXT_NOTE_KEYS = {"families", "from_text", "pattern", "unit_classes", "when", "unless", "line", "rule",
                           # DU-1 FIX-1: the Derivation tab's own words for the entry (the `read_notes.rule_line` precedent). Display only.
                           "rule_line"}
_PRICING_TEXT_NOTE_REQUIRED = {"families", "from_text", "pattern", "line", "rule"}
_PRICING_TEXT_NOTE_SOURCES = {"headings", "own_and_headings"}
_PRICING_COMPANION_KEYS = {"families", "words", "unit_class", "item", "line", "rule"}
_PRICING_FAMILY_MERGE_KEYS = {"family", "into", "absorbs", "words", "at", "line", "rule"}
_PRICING_NAMED_IN_ROW_KEYS = {"attr", "words", "refuse", "rule"}
_PRICING_UNSTOCKED_KEYS = {"words", "from_attr", "rule",
                           # VP-1 (owner 2026-11-12 23:59): on a several-item row the row-text word refuses only the item
                           # carrying it (`from_attr`); a word no item carries is named as the word. Needs `from_attr`.
                           "per_item"}
# ADP-5c (owner 2026-10-23 12:07 / 12:08): one `existing_work` entry -- the phrases, the install multiple, the plain words
# the working line starts with, and the ruling. Entries are tried IN ORDER and the first whose phrase is in the row's own
# text wins, so "removing and refixing of existing" is read by the refixing entry listed first.
_PRICING_EXISTING_WORK_KEYS = {"words", "install_times", "line", "rule"}
_PRICING_REFUSE_UC_KEYS = {"unit_class", "families", "attr", "value_contains", "words", "refuse", "rule"}
_PRICING_READ_NOTE_KEYS = {"families", "from_attr", "pattern", "unless", "line",
                           # VP-1 (G4): the Derivation tab's own words for the line. ABSENT => the generic wording.
                           "rule_line"}
# SLICE 12e-2: the closed shapes of `family_text` (see `_validate_family_text`).
_PRICING_FAMILY_TEXT_KEYS = {"map", "refuse", "line", "from_row",
                             # SLICE 12e-4b (owner D-3, 2026-10-13): `from_attr` -- the TEXT item definition that
                             # carries the family AS THE BoQ WRITES IT ("Pipe type as written"). Read only when
                             # the family answer is absent, by the same reader a typed family goes through.
                             "from_attr"}
_PRICING_FAMILY_TEXT_MAP_KEYS = {"from", "to", "rule"}
_PRICING_FAMILY_TEXT_REFUSE_KEYS = {"from", "refuse", "rule"}
_PRICING_FAMILY_TEXT_FROM_ROW_KEYS = {"rule", "refuse"}


def _words_ok(words):
    return isinstance(words, list) and words and all(isinstance(w, str) and w.strip() for w in words)


def _validate_named_in_row(rules, by_id, choice_attrs):
    """SLICE 12d-4a (owner D3) -- `list_spec.pricing.named_in_row`: a non-empty list of rules, each naming an
    `allow_none` CHOICE attribute of this category (only such an attribute can be answered "not mentioned"),
    a non-empty word list, the refusal sentence and the ruling. Refused by name otherwise."""
    loc = "list_spec.pricing.named_in_row"
    if not isinstance(rules, list) or not rules:
        _vthrow(f"{loc} must be a non-empty list.")
    for i, r in enumerate(rules):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_NAMED_IN_ROW_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if _PRICING_NAMED_IN_ROW_KEYS - set(r):
            _vthrow(f"{rloc} must carry attr / words / refuse / rule.")
        if r["attr"] not in choice_attrs or not by_id.get(r["attr"], {}).get("allow_none"):
            _vthrow(f"{rloc}.attr must be an allow_none choice attribute of this category.")
        if not _words_ok(r["words"]):
            _vthrow(f"{rloc}.words must be a non-empty list of words.")
        for key in ("refuse", "rule"):
            if not isinstance(r[key], str) or not r[key].strip():
                _vthrow(f"{rloc}.{key} must be a non-empty string.")


def _validate_family_merge(rules, fams, numbers):
    """ADP-5a (owner 2026-10-22, SCOPE-5a-1) -- `list_spec.pricing.family_merge`: a non-empty list of rules, each
    naming a priceable `family` and the priceable family it prices `into` (never itself), what fires it -- `absorbs`
    (priceable families whose item on the same row is the same thing, dropped) and / or `words` (in the row's text,
    its headings or their notes) -- optionally `at` (the number both families read, the one kept), the working
    `line` and the ruling. Refused by name otherwise."""
    loc = "list_spec.pricing.family_merge"
    if not isinstance(rules, list) or not rules:
        _vthrow(f"{loc} must be a non-empty list.")
    fams = fams if isinstance(fams, dict) else {}
    for i, r in enumerate(rules):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_FAMILY_MERGE_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        for key in ("family", "into", "line", "rule"):
            if not isinstance(r.get(key), str) or not r[key].strip():
                _vthrow(f"{rloc}.{key} must be a non-empty string.")
        for key in ("family", "into"):
            if r[key] not in fams:
                _vthrow(f"{rloc}.{key} '{r[key]}' is not a priceable family.")
        if r["family"] == r["into"]:
            _vthrow(f"{rloc}: a family cannot merge into itself.")
        if "absorbs" not in r and "words" not in r:
            _vthrow(f"{rloc} must carry absorbs and / or words.")
        if "absorbs" in r and (not isinstance(r["absorbs"], list) or not r["absorbs"]
                               or not all(isinstance(f, str) and f in fams and f != r["family"] for f in r["absorbs"])):
            _vthrow(f"{rloc}.absorbs must be a non-empty list of priceable families other than '{r['family']}'.")
        if "words" in r and not _words_ok(r["words"]):
            _vthrow(f"{rloc}.words must be a non-empty list of words.")
        if "at" in r:
            at = r["at"]
            needs = [set(fams[f].get("needs") or []) if isinstance(fams[f], dict) else set() for f in (r["family"], r["into"])]
            if not isinstance(at, str) or at not in (numbers or {}) or any(at not in n for n in needs):
                _vthrow(f"{rloc}.at must be a number both '{r['family']}' and '{r['into']}' need.")


def _validate_unstocked_materials(um, by_id, sku_attrs, numbers):
    """SLICE 12d-4a (owner D7) -- `list_spec.pricing.unstocked_materials`: an object with a non-empty word
    list, the ruling, and optionally `from_attr` -- a `text` item attribute the pricing does not read (the
    material AS WRITTEN), whose text is searched beside the row's own."""
    loc = "list_spec.pricing.unstocked_materials"
    if not isinstance(um, dict):
        _vthrow(f"{loc} must be an object.")
    unk = set(um) - _PRICING_UNSTOCKED_KEYS
    if unk:
        _vthrow(f"{loc}: unknown key(s): {', '.join(sorted(unk))}.")
    if not _words_ok(um.get("words")):
        _vthrow(f"{loc}.words must be a non-empty list of words.")
    if "per_item" in um and (um["per_item"] is not True or "from_attr" not in um):
        _vthrow(f"{loc}.per_item must be true, beside from_attr (the item's own copied words).")
    if not isinstance(um.get("rule"), str) or not um["rule"].strip():
        _vthrow(f"{loc}.rule must be a non-empty string.")
    if "from_attr" in um:
        fa = um["from_attr"]
        read_by_pricing = set(sku_attrs) | {src for n in numbers.values() for src in (n.get("from") or [])}
        if not isinstance(fa, str) or fa not in by_id:
            _vthrow(f"{loc}.from_attr must name an item attribute of this category.")
        if by_id[fa].get("type") != "text" or fa in read_by_pricing:
            _vthrow(f"{loc}.from_attr must be a text definition the pricing does not read.")


def _validate_existing_work(rules):
    """ADP-5c (owner 2026-10-23 12:07 / 12:08) -- `list_spec.pricing.existing_work`: a non-empty list of entries, each
    a non-empty phrase list, a positive `install_times` (removal 1, removal and refixing 2), the plain words its working
    line starts with and the ruling. A phrase in two entries is refused: the first entry would silently win."""
    loc = "list_spec.pricing.existing_work"
    if not isinstance(rules, list) or not rules:
        _vthrow(f"{loc} must be a non-empty list.")
    seen = {}
    for i, r in enumerate(rules):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_EXISTING_WORK_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if not _words_ok(r.get("words")):
            _vthrow(f"{rloc}.words must be a non-empty list of phrases.")
        for w in r["words"]:
            k = w.strip().lower()
            if k in seen:
                _vthrow(f"{rloc}.words repeats '{w}', already in entry {seen[k]}.")
            seen[k] = i
        t = r.get("install_times")
        if not isinstance(t, (int, float)) or isinstance(t, bool) or t <= 0:
            _vthrow(f"{rloc}.install_times must be a positive number.")
        for key in ("line", "rule"):
            if not isinstance(r.get(key), str) or not r[key].strip():
                _vthrow(f"{rloc}.{key} must be a non-empty string.")


def _strings_ok(r, rloc, keys):
    for key in keys:
        if not isinstance(r.get(key), str) or not r[key].strip():
            _vthrow(f"{rloc}.{key} must be a non-empty string.")


def _validate_stream_heading_default(rules, by_id, choice_attrs, fams, defaults):
    """ADP-5d (owner R6b; Q1 (B), 2026-10-24) -- `list_spec.pricing.stream_heading_default`: a non-empty list, each naming
    a choice attribute with a RULED default for every family listed (a rule whose default is missing never executes), a
    choice attribute whose values hold both 'supply' and 'return' (the air streams), priceable families, the damper words,
    the line (it may carry {value}) and the ruling."""
    loc = "list_spec.pricing.stream_heading_default"
    if not isinstance(rules, list) or not rules:
        _vthrow(f"{loc} must be a non-empty list.")
    for i, r in enumerate(rules):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_STREAM_HEADING_KEYS - {"rules_page_line"}   # CAT-1: the optional ruled rules-page sentence
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if "rules_page_line" in r:
            _sentence(r, "rules_page_line", rloc)
        if _PRICING_STREAM_HEADING_KEYS - set(r):
            _vthrow(f"{rloc} must carry {' / '.join(sorted(_PRICING_STREAM_HEADING_KEYS))}.")
        if r["attr"] not in choice_attrs:
            _vthrow(f"{rloc}.attr must be a choice attribute of this category.")
        sa = r["streams_attr"]
        if sa not in by_id or by_id[sa].get("type") != "choice" or not {"supply", "return"} <= set(by_id[sa].get("values") or []):
            _vthrow(f"{rloc}.streams_attr must be a choice definition whose values include supply and return.")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must be a non-empty list of priceable families.")
        d = (defaults or {}).get(r["attr"])
        for f in r["families"]:
            if not isinstance(d, dict) or ((d.get("by_family") or {}).get(f) is None and d.get("value") is None):
                _vthrow(f"{rloc}: '{f}' has no ruled default for '{r['attr']}' (defaults), so the rule could never price.")
        if not _words_ok(r["words"]):
            _vthrow(f"{rloc}.words must be a non-empty list of words.")
        _strings_ok(r, rloc, ("line", "rule"))


def _validate_text_notes(rules, by_id, fams, ucls):
    """ADP-5d (owner R9 / R13; Q4, 2026-10-24) -- `list_spec.pricing.text_notes`: a non-empty list, each naming priceable
    families, the text it reads ('headings' or 'own_and_headings'), a regular expression that compiles, optionally the
    unit classes and a raw answer (`when`: an item attribute and the value) it is limited to, the line and the ruling."""
    loc = "list_spec.pricing.text_notes"
    if not isinstance(rules, list) or not rules:
        _vthrow(f"{loc} must be a non-empty list.")
    for i, r in enumerate(rules):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_TEXT_NOTE_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if _PRICING_TEXT_NOTE_REQUIRED - set(r):
            _vthrow(f"{rloc} must carry {' / '.join(sorted(_PRICING_TEXT_NOTE_REQUIRED))}.")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must be a non-empty list of priceable families.")
        if r["from_text"] not in _PRICING_TEXT_NOTE_SOURCES:
            _vthrow(f"{rloc}.from_text must be one of {', '.join(sorted(_PRICING_TEXT_NOTE_SOURCES))}.")
        try:
            re.compile(r["pattern"])
        except (re.error, TypeError):
            _vthrow(f"{rloc}.pattern must be a regular expression.")
        if "unit_classes" in r and (not isinstance(r["unit_classes"], list) or not r["unit_classes"]
                                    or not all(u in ucls for u in r["unit_classes"])):
            _vthrow(f"{rloc}.unit_classes must be a non-empty list of unit_classes keys.")
        if "when" in r:
            w = r["when"]
            if not isinstance(w, dict) or set(w) != {"attr", "equals"} or w["attr"] not in by_id \
                    or not isinstance(w["equals"], str) or not w["equals"].strip():
                _vthrow(f"{rloc}.when must be {{attr, equals}}: an item attribute and the value it holds.")
        if "unless" in r:
            u = r["unless"]
            if not isinstance(u, dict) or not ({"attr", "equals"} <= set(u) <= {"attr", "equals", "own_words"}) or u["attr"] not in by_id \
                    or not isinstance(u["equals"], str) or not u["equals"].strip() \
                    or ("own_words" in u and not isinstance(u["own_words"], bool)):
                _vthrow(f"{rloc}.unless must be {{attr, equals[, own_words]}}: an item attribute, the value it holds, and whether the "
                        "row's own words still show the line.")
        _strings_ok(r, rloc, ("line", "rule"))
        if "rule_line" in r:
            _strings_ok(r, rloc, ("rule_line",))


def _validate_rule_lines(lines, loc="list_spec.pricing.rule_lines"):
    """DU-1 FIX-3 -- `list_spec.pricing.rule_lines`: a non-empty list of {rule, title[, detail]}, each a non-empty string, the rule
    ids unique (one line per code rule)."""
    if not isinstance(lines, list) or not lines:
        _vthrow(f"{loc} must be a non-empty list.")
    seen = set()
    for i, r in enumerate(lines):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _RULE_LINE_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        _strings_ok(r, rloc, ("rule", "title") + (("detail",) if "detail" in r else ()))
        if r["rule"] in seen:
            _vthrow(f"{rloc}.rule '{r['rule']}' is declared twice.")
        seen.add(r["rule"])


def _validate_gauge(g, loc, pr, by_id):
    """DU-1 (DR2 / DR3 / DR4 / DR12) -- a sheet-gauge number reader: `families` (priceable families of this config), `mm` (gauge
    number -> mm, positive), `standard_mm` ([{from, to, gauge}], from <= to, gauge in mm), optional `by_size` ({from: a text item
    definition, dimension: {family: words}, bands: {family: [{max: number or null (last), gauge}]}}, the bands ascending), `lines`
    (the nine sentences, optionally thicker_by_family / existing_any_gauge)."""
    if not isinstance(g, dict) or not ({"families", "mm", "standard_mm", "lines"} <= set(g) <= _GAUGE_KEYS):
        _vthrow(f"{loc} needs families, mm, standard_mm, lines (and optionally by_size).")
    fams = pr.get("families") or {}
    if not isinstance(g["families"], list) or not g["families"] or not all(f in fams for f in g["families"]):
        _vthrow(f"{loc}.families must be a non-empty list of priceable families.")
    mm = g["mm"]
    if not isinstance(mm, dict) or not mm or not all(isinstance(k, str) and k.isdigit() and _is_finite_number(v) and v > 0 for k, v in mm.items()):
        _vthrow(f"{loc}.mm must map gauge numbers to positive mm.")
    for i, r in enumerate(g["standard_mm"] if isinstance(g["standard_mm"], list) else [None]):
        if not isinstance(r, dict) or set(r) != {"from", "to", "gauge"} or not _is_finite_number(r.get("from")) or not _is_finite_number(r.get("to")) \
                or r["from"] > r["to"] or r.get("gauge") not in mm:
            _vthrow(f"{loc}.standard_mm[{i}] must be {{from, to, gauge}} with from <= to and a gauge of mm.")
    if "by_size" in g:
        b = g["by_size"]
        if not isinstance(b, dict) or set(b) != {"from", "dimension", "bands"} or b.get("from") not in by_id or by_id[b["from"]].get("type") != "text":
            _vthrow(f"{loc}.by_size needs exactly from (a text item definition), dimension and bands.")
        for fam, bands in (b["bands"] or {}).items():
            if fam not in g["families"] or not isinstance(bands, list) or not bands:
                _vthrow(f"{loc}.by_size.bands['{fam}'] must be a non-empty list for a gauge family.")
            prev = 0
            for j, band in enumerate(bands):
                last = j == len(bands) - 1
                ok = isinstance(band, dict) and set(band) == {"max", "gauge"} and band.get("gauge") in mm \
                    and ((band["max"] is None and last) or (_is_finite_number(band["max"]) and band["max"] > prev))
                if not ok:
                    _vthrow(f"{loc}.by_size.bands['{fam}'][{j}] must be {{max, gauge}}: max ascending, null only on the last band.")
                prev = band["max"] if band["max"] is not None else prev
            if not _nonempty_str((b["dimension"] or {}).get(fam)):
                _vthrow(f"{loc}.by_size.dimension['{fam}'] must name the size the band reads.")
    lines = g["lines"]
    if not isinstance(lines, dict) or not (_GAUGE_LINES <= set(lines) <= _GAUGE_LINES | _GAUGE_LINES_OPTIONAL):
        _vthrow(f"{loc}.lines needs exactly {', '.join(sorted(_GAUGE_LINES))} (and optionally {', '.join(sorted(_GAUGE_LINES_OPTIONAL))}).")
    for k in _GAUGE_LINES:
        _strings_ok(lines, f"{loc}.lines", (k,))
    if "existing_any_gauge" in lines:
        _strings_ok(lines, f"{loc}.lines", ("existing_any_gauge",))
    tbf = lines.get("thicker_by_family")
    if tbf is not None and (not isinstance(tbf, dict) or not all(f in g["families"] and _nonempty_str(t) for f, t in tbf.items())):
        _vthrow(f"{loc}.lines.thicker_by_family must map gauge families to sentences.")


def _validate_sheet_insulation(si, spec):
    """DU-3 (R1 / R2) -- `list_spec.pricing.sheet_insulation`: the insulation category, the section it governs (a delegated section of
    THIS config with an include_when toggle), five regular expressions (duct / insulation / plain Insulation heading / never: pipe,
    AHU, plant, equipment / building surfaces), the preamble length (a positive whole number), the per-sq.m and running-metre unit
    spellings, the Pricing Input id that holds the coverage threshold (read live by the panel), and the four lines."""
    loc = "list_spec.pricing.sheet_insulation"
    if isinstance(si, dict) and set(si) == _SHEET_INSULATION_KEYS_RETIRED:
        return _validate_sheet_insulation_retired(si, spec)
    if not isinstance(si, dict) or set(si) != _SHEET_INSULATION_KEYS:
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_SHEET_INSULATION_KEYS))}.")
    secs = [s for s in (spec.get("sections") or []) if isinstance(s, dict) and s.get("id") == si.get("section")]
    if len(secs) != 1 or secs[0].get("category_id") != si.get("category") or not secs[0].get("include_when"):
        _vthrow(f"{loc}.section must name this config's delegated section of '{si.get('category')}' that has an include_when toggle.")
    for k in ("duct_words", "insulation_words", "plain_heading_words", "never_words", "surface_words"):
        try:
            re.compile(si[k])
        except (re.error, TypeError):
            _vthrow(f"{loc}.{k} must be a regular expression.")
    if not (isinstance(si["preamble_chars"], int) and not isinstance(si["preamble_chars"], bool) and si["preamble_chars"] > 0):
        _vthrow(f"{loc}.preamble_chars must be a positive whole number.")
    for k in ("area_units", "length_units"):
        if not isinstance(si[k], list) or not si[k] or not all(_nonempty_str(u) for u in si[k]):
            _vthrow(f"{loc}.{k} must be a non-empty list of unit spellings.")
    if not _nonempty_str(si["threshold_input"]):
        _vthrow(f"{loc}.threshold_input must name a Pricing Input.")
    if not isinstance(si["lines"], dict) or set(si["lines"]) != _SHEET_INSULATION_LINES:
        _vthrow(f"{loc}.lines needs exactly {', '.join(sorted(_SHEET_INSULATION_LINES))}.")
    for k in _SHEET_INSULATION_LINES:
        _strings_ok(si["lines"], f"{loc}.lines", (k,))
    if "{rows}" not in si["lines"]["covered"] or "{rows}" not in si["lines"]["double_count"]:
        _vthrow(f"{loc}.lines.covered and .double_count must name the rows ({{rows}}).")


def _validate_combination_warning(cw, pr):
    """VAV-2a (B9) -- `list_spec.pricing.combination_warning`: the box families (families of this config), the share's Pricing Input id,
    the warning line ({n} other lines, {x} their rate, {y} the row's rate), optionally the one-line form, and the line when the input is
    not set. Whether the input is a Pricing Input item is the cross-item check (`scope_problems`)."""
    loc = "list_spec.pricing.combination_warning"
    if not isinstance(cw, dict) or not (_COMBINATION_WARNING_KEYS <= set(cw) <= _COMBINATION_WARNING_KEYS | _COMBINATION_WARNING_OPTIONAL):
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_COMBINATION_WARNING_KEYS))} (and optionally line_one, heading).")
    fams = cw.get("box_families")
    known = set((pr.get("families") or {}).keys())
    if not isinstance(fams, list) or not fams or not all(isinstance(f, str) and f in known for f in fams) or len(set(fams)) != len(fams):
        _vthrow(f"{loc}.box_families must be a non-empty list of this config's families (each once).")
    if not _nonempty_str(cw.get("share_input")):
        _vthrow(f"{loc}.share_input must name a Pricing Input.")
    _sentence(cw, "line", loc, ("{n}", "{x}", "{y}"))
    if "line_one" in cw:
        _sentence(cw, "line_one", loc, ("{x}", "{y}"))
    # VAV-2b1 (R11, owner 18:06 "more prominent"): the block heading
    if "heading" in cw and not _nonempty_str(cw["heading"]):
        _vthrow(f"{loc}.heading must be a non-empty string.")
    _sentence(cw, "input_missing", loc)
    # VAV-2b2 (R9, owner 2026-11-21 10:52 / 10:54 "a"): the block names each extra with its amount
    if "names" in cw:
        nm = cw["names"]
        if not isinstance(nm, dict) or set(nm) != {"intro", "intro_one", "extra", "total"}:
            _vthrow(f"{loc}.names needs exactly intro, intro_one, extra, total.")
        _sentence(nm, "intro", f"{loc}.names", ("{n}",))
        _sentence(nm, "intro_one", f"{loc}.names")
        _sentence(nm, "extra", f"{loc}.names", ("{label}", "{x}"))
        _sentence(nm, "total", f"{loc}.names", ("{x}", "{y}"))


def _word_list(v, where):
    if not isinstance(v, list) or not v or not all(isinstance(x, str) and x.strip() for x in v):
        _vthrow(f"{where} must be a non-empty list of unit spellings.")


def _lines_exactly(d, keys, where):
    if not isinstance(d, dict) or set(d) != keys:
        _vthrow(f"{where} needs exactly {', '.join(sorted(keys))}.")
    for k in keys:
        _sentence(d, k, where)


def _validate_own_row_check(oc, spec):
    """VAV-2a (B3 / B4 / QR-C1) -- `list_spec.pricing.own_row_check`: the 90% input, the shared word tables (regular expressions), the unit
    lists, the extras (each a label, a target -- a section's family, an own family, or a box attribute's from -> to -- and its words) and
    the lines. Whether the input is a Pricing Input item is the cross-item check (`scope_problems`)."""
    loc = "list_spec.pricing.own_row_check"
    pr = spec.get("pricing") or {}
    if not isinstance(oc, dict) or not (_OWN_ROW_CHECK_KEYS <= set(oc) <= _OWN_ROW_CHECK_KEYS | {"serves", "zero_rows"}):
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_OWN_ROW_CHECK_KEYS))} (and optionally serves, zero_rows).")
    # VAV-2b1 (rule 4, owner 2026-11-20 21:05 / 21:47): an own row with quantity 0 / blank on a sheet with VAV quantities is not charged
    # separately -- the two lines (an extra; the integrator's attribute)
    if "zero_rows" in oc:
        zr = oc["zero_rows"]
        if not isinstance(zr, dict) or set(zr) != {"line", "attr_line"}:
            _vthrow(f"{loc}.zero_rows needs exactly line, attr_line.")
        _sentence(zr, "line", f"{loc}.zero_rows", ("{rows}",))
        _sentence(zr, "attr_line", f"{loc}.zero_rows", ("{rows}",))
    # VAV-2a2 (B8; owner 2026-11-19 18:56, QR-C2 (a) 2026-11-20 00:34): `serves` -- a row whose own description names the extra before any box
    # words counts as that extra's own row, for the extras it names by label
    if "serves" in oc:
        sv = oc["serves"]
        if not isinstance(sv, dict) or "item_first" not in sv or set(sv) - {"item_first", "extras", "presence_decides", "also"} or not isinstance(sv["item_first"], bool):
            _vthrow(f"{loc}.serves needs item_first (true / false) and optionally extras, presence_decides and also.")
        if "presence_decides" in sv and not isinstance(sv["presence_decides"], bool):
            _vthrow(f"{loc}.serves.presence_decides must be true or false.")
        labels = {e.get("label") for e in (oc.get("extras") or []) if isinstance(e, dict)}
        if "extras" in sv and (not isinstance(sv["extras"], list) or not sv["extras"] or not all(x in labels for x in sv["extras"])):
            _vthrow(f"{loc}.serves.extras must list labels of this check's extras.")
        # VAV-2b1 (R13, owner 2026-11-20 14:10 "2 yes"): the item-first test for more extras (the VAV integrator)
        if "also" in sv and (not isinstance(sv["also"], list) or not sv["also"] or not all(x in labels for x in sv["also"])):
            _vthrow(f"{loc}.serves.also must list labels of this check's extras.")
    if not _nonempty_str(oc["threshold_input"]):
        _vthrow(f"{loc}.threshold_input must name a Pricing Input.")
    for k in ("box_words", "existing_words", "artefact_words", "cable_words", "vav_words"):
        _pattern(oc[k], f"{loc}.{k}")
    _word_list(oc["metre_units"], f"{loc}.metre_units")
    _word_list(oc["count_units"], f"{loc}.count_units")
    # VAV-2c1 (QR-N): the two optional lines of the cases the reworded sentences would not be true for
    opt = [k for k in _OWN_ROW_CHECK_LINES_OPTIONAL if isinstance(oc["lines"], dict) and k in oc["lines"]]
    _lines_exactly(oc["lines"], _OWN_ROW_CHECK_LINES | set(opt), f"{loc}.lines")
    for k in ["not_added", "double_count", "rate_only", "attr_changed"] + opt:
        if "{rows}" not in oc["lines"][k]:
            _vthrow(f"{loc}.lines.{k} must name {{rows}}.")
    exs = oc["extras"]
    if not isinstance(exs, list) or not exs:
        _vthrow(f"{loc}.extras must be a non-empty list.")
    fams = set((pr.get("families") or {}).keys())
    secs = {s.get("id"): s for s in (spec.get("sections") or []) if isinstance(s, dict) and s.get("category_id")}
    attrs = {d.get("id"): d for d in (spec.get("attribute_definitions") or []) if isinstance(d, dict)}
    for i, e in enumerate(exs):
        w = f"{loc}.extras[{i}]"
        if not isinstance(e, dict) or not (_OWN_ROW_EXTRA_KEYS <= set(e) <= _OWN_ROW_EXTRA_KEYS | _OWN_ROW_EXTRA_OPTIONAL):
            _vthrow(f"{w} needs label, target and words (and optionally {', '.join(sorted(_OWN_ROW_EXTRA_OPTIONAL))}).")
        if not _nonempty_str(e["label"]):
            _vthrow(f"{w}.label must be a non-empty string.")
        _pattern(e["words"], f"{w}.words")
        for k in ("not_words", "near_words", "not_near_words"):
            if k in e:
                _pattern(e[k], f"{w}.{k}")
        for k in ("near_chars", "not_near_chars"):
            if k in e and (not isinstance(e[k], int) or isinstance(e[k], bool) or e[k] < 1):
                _vthrow(f"{w}.{k} must be a positive whole number.")
        for k in ("needs_vav", "presence_only"):
            if k in e and not isinstance(e[k], bool):
                _vthrow(f"{w}.{k} must be true or false.")
        t = e["target"]
        if not isinstance(t, dict) or not t:
            _vthrow(f"{w}.target must be an object.")
        if "attr" in t:
            if set(t) - {"attr", "from", "to", "family"} or not {"from", "to"} <= set(t):
                _vthrow(f"{w}.target with attr needs from and to (and optionally family).")
            d = attrs.get(t["attr"])
            if d is None or d.get("type") != "choice" or t["from"] not in (d.get("values") or []) or t["to"] not in (d.get("values") or []):
                _vthrow(f"{w}.target: '{t.get('attr')}' must be a choice attribute of this config whose values hold from and to.")
            if "family" in t and t["family"] not in fams:
                _vthrow(f"{w}.target.family '{t['family']}' is not a family of this config.")
        elif "section" in t:
            if set(t) != {"section", "family"} or t["section"] not in secs:
                _vthrow(f"{w}.target with section needs exactly section (a delegated section of this config) and family.")
            if t["family"] not in (secs[t["section"]].get("families") or []):
                _vthrow(f"{w}.target.family '{t.get('family')}' is not offered by section '{t['section']}'.")
        else:
            if set(t) != {"family"} or t["family"] not in fams:
                _vthrow(f"{w}.target must name a family of this config, a section's family, or a box attribute.")


def _validate_band_from(bf, spec):
    """VAV-2a2 (B1 / B2 / B3 / B4; owner R1 2026-11-18 22:16 / 23:53, R2 22:18 / 22:21, QR-3c (a) 2026-11-19 00:57, R3 13:31 / 13:46) --
    `list_spec.pricing.band_from`: the band attribute (a choice definition whose values are the bands), the families (of this config),
    the airflow / inlet text definitions, the bands in rising order (each a value of the attribute, its max CFM), the edge rule, the
    inlet table (rising inches, each band a value), the mm per inch, the group label, the five tags and the lines."""
    loc = "list_spec.pricing.band_from"
    if not isinstance(bf, dict) or not (_BAND_FROM_KEYS <= set(bf) <= _BAND_FROM_KEYS | {"lower_limit"}):
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_BAND_FROM_KEYS))} (and optionally lower_limit).")
    # VAV-2b1 (R12, owner 2026-11-20 14:10 "1a"): an airflow written as a lower limit only -> the band above, with its line and tag
    if "lower_limit" in bf:
        ll = bf["lower_limit"]
        if not isinstance(ll, dict) or set(ll) != {"words", "line", "tag"}:
            _vthrow(f"{loc}.lower_limit needs exactly words, line, tag.")
        _pattern(ll["words"], f"{loc}.lower_limit.words")
        _sentence(ll, "line", f"{loc}.lower_limit", ("{said}", "{band}"))
        if not _nonempty_str(ll["tag"]):
            _vthrow(f"{loc}.lower_limit.tag must be a non-empty string.")
    pr = spec.get("pricing") or {}
    defs = {d.get("id"): d for d in (spec.get("attribute_definitions") or []) if isinstance(d, dict)}
    d = defs.get(bf["attr"])
    if d is None or d.get("type") != "choice":
        _vthrow(f"{loc}.attr must be a choice attribute of this config.")
    values = d.get("values") or []
    for k in ("airflow_attr", "inlet_attr"):
        if (defs.get(bf[k]) or {}).get("type") != "text":
            _vthrow(f"{loc}.{k} must be a text attribute of this config.")
    fams = set((pr.get("families") or {}).keys())
    if not isinstance(bf["families"], list) or not bf["families"] or not all(f in fams for f in bf["families"]):
        _vthrow(f"{loc}.families must list families of this config.")
    bands = bf["bands"]
    if not isinstance(bands, list) or not bands or any(not isinstance(b, dict) or set(b) != {"value", "max"} or b["value"] not in values
                                                        or not isinstance(b["max"], (int, float)) or isinstance(b["max"], bool) or b["max"] <= 0 for b in bands):
        _vthrow(f"{loc}.bands must be a list of {{value, max}}: each value one of {bf['attr']}'s, each max a positive number.")
    if [b["max"] for b in bands] != sorted({b["max"] for b in bands}):
        _vthrow(f"{loc}.bands must rise by max, each max once.")
    if bf["edge"] not in ("lower", "upper"):
        _vthrow(f"{loc}.edge must be 'lower' or 'upper'.")
    tbl = bf["inlet_table"]
    if not isinstance(tbl, list) or not tbl or any(not isinstance(r, dict) or set(r) != {"inch", "band"} or r["band"] not in values
                                                    or not isinstance(r["inch"], (int, float)) or isinstance(r["inch"], bool) or r["inch"] <= 0 for r in tbl):
        _vthrow(f"{loc}.inlet_table must be a list of {{inch, band}}: each band one of {bf['attr']}'s, each inch a positive number.")
    if [r["inch"] for r in tbl] != sorted({r["inch"] for r in tbl}):
        _vthrow(f"{loc}.inlet_table must rise by inch, each size once.")
    if not isinstance(bf["mm_per_inch"], (int, float)) or isinstance(bf["mm_per_inch"], bool) or bf["mm_per_inch"] <= 0:
        _vthrow(f"{loc}.mm_per_inch must be a positive number.")
    if not _nonempty_str(bf["group"]):
        _vthrow(f"{loc}.group must be a non-empty string.")
    _lines_exactly(bf["tags"], _BAND_FROM_TAGS, f"{loc}.tags")
    _lines_exactly(bf["lines"], _BAND_FROM_LINES, f"{loc}.lines")


def _validate_sheet_shares(ss, spec):
    """VAV-2b1 (B1 - B5; owner 2026-11-20 14:18 - 18:44) -- `list_spec.pricing.sheet_shares`: the row reading's three attributes and its
    values; which rows count (box families of this config; blank / 0 quantities "skip" or "sheet_off"); the shares (each its parts --
    a count per Pricing Input, a SKU by kind / attribute / value -- optionally a BCS sum on one part's markups and the shares it replaces);
    the separate-row tests (the own-row extra shape, by share); the labels and lines. Whether each input is a Pricing Input item and each
    SKU an item is the cross-item check (`scope_problems`)."""
    loc = "list_spec.pricing.sheet_shares"
    # VAV-2b1 v80 (owner 01:15 - 01:36): the optional `whole` list (the full-rate, per-unit mode of a share)
    if not isinstance(ss, dict) or set(ss) - {"whole", "double_count", "not_added_by"} != _SHEET_SHARES_KEYS:
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_SHEET_SHARES_KEYS))} (and optionally whole, double_count, not_added_by).")
    if "whole" in ss:
        _validate_sheet_shares_whole(ss["whole"], ss, f"{loc}.whole")
    if "double_count" in ss:
        _validate_double_count(ss["double_count"], ss, spec, f"{loc}.double_count")
    if "not_added_by" in ss:
        _validate_not_added_by(ss["not_added_by"], ss, f"{loc}.not_added_by")
    pr = spec.get("pricing") or {}
    rd = ss["reading"]
    if not isinstance(rd, dict) or set(rd) != _SHEET_SHARES_READING:
        _vthrow(f"{loc}.reading needs exactly {', '.join(sorted(_SHEET_SHARES_READING))}.")
    for k in ("controller_attr", "by_others_attr", "dp_attr", "yes"):
        if not _nonempty_str(rd[k]):
            _vthrow(f"{loc}.reading.{k} must be a non-empty string.")
    if not isinstance(rd["values"], dict) or set(rd["values"]) != _SHEET_SHARES_VALUES or not all(_nonempty_str(v) for v in rd["values"].values()):
        _vthrow(f"{loc}.reading.values needs exactly {', '.join(sorted(_SHEET_SHARES_VALUES))} (non-empty strings).")
    ct = ss["count"]
    fams = set((pr.get("families") or {}).keys())
    if not isinstance(ct, dict) or set(ct) != {"box_families", "blank"}:
        _vthrow(f"{loc}.count needs exactly box_families, blank.")
    if not isinstance(ct["box_families"], list) or not ct["box_families"] or not all(f in fams for f in ct["box_families"]):
        _vthrow(f"{loc}.count.box_families must list families of this config.")
    if ct["blank"] not in ("skip", "sheet_off"):
        _vthrow(f"{loc}.count.blank must be 'skip' or 'sheet_off'.")
    shares = ss["shares"]
    if not isinstance(shares, list) or not shares:
        _vthrow(f"{loc}.shares must be a non-empty list.")
    ids = []
    for n, sh in enumerate(shares):
        w = f"{loc}.shares[{n}]"
        if not isinstance(sh, dict) or not (_SHARE_KEYS <= set(sh) <= _SHARE_KEYS | _SHARE_OPTIONAL):
            _vthrow(f"{w} needs exactly {', '.join(sorted(_SHARE_KEYS))} (and optionally {', '.join(sorted(_SHARE_OPTIONAL))}).")
        for k in ("id", "label", "heading", "add_label", "item"):
            if not _nonempty_str(sh[k]):
                _vthrow(f"{w}.{k} must be a non-empty string.")
        ids.append(sh["id"])
        parts = sh["parts"]
        if not isinstance(parts, list) or not parts:
            _vthrow(f"{w}.parts must be a non-empty list.")
        pids = []
        for m, pt in enumerate(parts):
            pw = f"{w}.parts[{m}]"
            if not isinstance(pt, dict) or set(pt) != _SHARE_PART_KEYS:
                _vthrow(f"{pw} needs exactly {', '.join(sorted(_SHARE_PART_KEYS))}.")
            for k in ("id", "label", "per_label", "per_input"):
                if not _nonempty_str(pt[k]):
                    _vthrow(f"{pw}.{k} must be a non-empty string.")
            # CAT-1 (CAT-D1 E2 R-A; owner 2026-11-26 00:06 "share items by REFERENCE"): a part's SKU is named by its item_uid and
            # the attribute its name is read from ({item_uid, attr}: the name is read LIVE, never copied); the typed form
            # {kind, attr, value} stays valid for the older files. Either way the reference gate refuses one that resolves to nothing.
            sku = pt["sku"]
            if not isinstance(sku, dict) or set(sku) not in ({"kind", "attr", "value"}, {"item_uid", "attr"})                     or not all(_nonempty_str(v) for v in sku.values()):
                _vthrow(f"{pw}.sku needs exactly item_uid, attr (or the typed kind, attr, value) - non-empty strings.")
            pids.append(pt["id"])
        if len(set(pids)) != len(pids):
            _vthrow(f"{w}.parts ids must be unique.")
        if "bcs_of" in sh and sh["bcs_of"] not in pids:
            _vthrow(f"{w}.bcs_of must name one of its parts.")
        if len(parts) > 1 and "bcs_of" not in sh:
            _vthrow(f"{w} with more than one part needs bcs_of (whose markups the BCS sum takes).")
        if "replaces_line" in sh and not _nonempty_str(sh["replaces_line"]):
            _vthrow(f"{w}.replaces_line must be a non-empty string.")
    if len(set(ids)) != len(ids):
        _vthrow(f"{loc}.shares ids must be unique.")
    for n, sh in enumerate(shares):
        if "replaces" in sh and (not isinstance(sh["replaces"], list) or not sh["replaces"] or not all(x in ids and x != sh["id"] for x in sh["replaces"])):
            _vthrow(f"{loc}.shares[{n}].replaces must list other shares' ids.")
    sep = ss["separate"]
    if not isinstance(sep, dict) or not ({"extras"} <= set(sep) <= {"extras", "artefact_words"}):
        _vthrow(f"{loc}.separate needs extras (and optionally artefact_words).")
    if not isinstance(sep["extras"], list):
        _vthrow(f"{loc}.separate.extras must be a list.")
    for n, e in enumerate(sep["extras"]):
        w = f"{loc}.separate.extras[{n}]"
        if not isinstance(e, dict) or not (_SHARE_SEPARATE_KEYS <= set(e) <= _SHARE_SEPARATE_KEYS | _SHARE_SEPARATE_OPTIONAL):
            _vthrow(f"{w} needs exactly {', '.join(sorted(_SHARE_SEPARATE_KEYS))} (and optionally {', '.join(sorted(_SHARE_SEPARATE_OPTIONAL))}).")
        if e["share"] not in ids or not _nonempty_str(e["label"]):
            _vthrow(f"{w} must name a share and carry a label.")
        _pattern(e["words"], f"{w}.words")
        for k in ("not_words", "near_words", "not_near_words", "controls_vav_words"):
            if k in e:
                _pattern(e[k], f"{w}.{k}")
        if "controls_vav_words" in e and not e.get("not_integrator_rows"):
            _vthrow(f"{w}.controls_vav_words needs not_integrator_rows.")
    for k, v in (sep.get("artefact_words") or {}).items():
        if k not in ids:
            _vthrow(f"{loc}.separate.artefact_words keys must be share ids.")
        _pattern(v, f"{loc}.separate.artefact_words.{k}")
    # VAV-2b2 (R15): two optional labels ("cost" for "BCS"; "Number of VAVs" in the Calculator)
    _lines_exactly({k: v for k, v in ss["labels"].items() if k not in _SHEET_SHARES_LABELS_OPTIONAL} if isinstance(ss["labels"], dict) else ss["labels"],
                   _SHEET_SHARES_LABELS, f"{loc}.labels")
    for k in _SHEET_SHARES_LABELS_OPTIONAL:
        if k in ss["labels"] and not _nonempty_str(ss["labels"][k]):
            _vthrow(f"{loc}.labels.{k} must be a non-empty string.")
    # VAV-2b1 v80 (owner 01:16 / "b" 01:21): the optional not_box_row line (under a share the user adds on a row that is not a VAV box row)
    _lines_exactly({k: v for k, v in ss["lines"].items() if k not in _SHEET_SHARES_LINES_OPTIONAL} if isinstance(ss["lines"], dict) else ss["lines"],
                   _SHEET_SHARES_LINES, f"{loc}.lines")
    for k in _SHEET_SHARES_LINES_OPTIONAL:
        if k in ss["lines"]:
            _sentence(ss["lines"], k, f"{loc}.lines")
    for k in ("not_added", "rate_only"):
        if "{share}" not in ss["lines"][k]:
            _vthrow(f"{loc}.lines.{k} must name {{share}}.")
    if "{rows}" not in ss["lines"]["not_added"] or "{n}" not in ss["lines"]["blank_rows"]:
        _vthrow(f"{loc}.lines.not_added must name {{rows}} and .blank_rows {{n}}.")
    if "{rows}" not in ss["lines"]["zero_row"]:
        _vthrow(f"{loc}.lines.zero_row must name {{rows}}.")


def _validate_withdrawn_families(wd, spec):
    """VAV-2b1 (R2 / R8) -- `list_spec.pricing.withdrawn_families`: families of this config or of its delegated sections, each once."""
    loc = "list_spec.pricing.withdrawn_families"
    pr = spec.get("pricing") or {}
    known = set((pr.get("families") or {}).keys())
    for s in spec.get("sections") or []:
        if isinstance(s, dict):
            known |= set(s.get("families") or [])
    if not isinstance(wd, list) or not wd or len(set(wd)) != len(wd) or not all(isinstance(f, str) and f in known for f in wd):
        _vthrow(f"{loc} must list families of this config or of its sections, each once.")


def _validate_sheet_shares_whole(wl, ss, loc):
    """VAV-2b1 v80 (owner 2026-11-21 01:15 / 01:21 / 01:31 / 01:32 "A") -- `sheet_shares.whole`: each entry a full-rate, per-unit mode of ONE
    share (`share` an id of `shares`), its edit key (unique, not a share id), its list label / heading / unit word, the pre-fill line naming
    {V} {q} {n} {unit}, the per-unit suffix; optional `fixed` counts (parts of that share -> a positive whole number), optional
    `count_without_vavs` (a positive whole number) and the double-count `line`."""
    shares = {sh.get("id"): sh for sh in ss.get("shares") or [] if isinstance(sh, dict)}
    if not isinstance(wl, list) or not wl:
        _vthrow(f"{loc} must be a non-empty list.")
    keys = set()
    for w in wl:
        if not isinstance(w, dict) or not {"key", "share", "label", "heading", "unit_word", "prefill_line", "per_unit"} <= set(w) \
                or not set(w) <= {"key", "share", "label", "heading", "unit_word", "prefill_line", "per_unit", "fixed", "count_without_vavs", "line",
                                  "for_count", "fixed_when"}:
            _vthrow(f"{loc} entries need key / share / label / heading / unit_word / prefill_line / per_unit (fixed / count_without_vavs / line optional).")
        if w["share"] not in shares or not _nonempty_str(w["key"]) or w["key"] in shares or w["key"] in keys:
            _vthrow(f"{loc}.share must name a share and key must be a new, unique edit key.")
        keys.add(w["key"])
        for k in ("label", "heading", "unit_word", "per_unit"):
            if not _nonempty_str(w[k]):
                _vthrow(f"{loc}.{k} must be a non-empty string.")
        if not all(t in w["prefill_line"] for t in ("{V}", "{q}", "{n}", "{unit}")):
            _vthrow(f"{loc}.prefill_line must name {{V}}, {{q}}, {{n}} and {{unit}}.")
        parts = {p.get("id") for p in shares[w["share"]].get("parts") or [] if isinstance(p, dict)}
        fx = w.get("fixed", {})
        if not isinstance(fx, dict) or not all(k in parts and isinstance(v, int) and not isinstance(v, bool) and v > 0 for k, v in fx.items()):
            _vthrow(f"{loc}.fixed must map parts of its share to positive whole numbers.")
        cw = w.get("count_without_vavs", 1)
        if not isinstance(cw, int) or isinstance(cw, bool) or cw < 1:
            _vthrow(f"{loc}.count_without_vavs must be a positive whole number.")
        if "line" in w and not _nonempty_str(w["line"]):
            _vthrow(f"{loc}.line must be a non-empty sentence.")
        # VAV-2c3 FIX-2 (B2-2): the row's words that fix more parts of the share (one controller per unit)
        if "fixed_when" in w:
            fw = w["fixed_when"]
            if not isinstance(fw, dict) or not {"words", "fixed"} <= set(fw) or not set(fw) <= {"words", "fixed", "line"}:
                _vthrow(f"{loc}.fixed_when needs words and fixed (line optional).")
            _pattern(fw["words"], f"{loc}.fixed_when.words")
            if not isinstance(fw["fixed"], dict) or not fw["fixed"] or not all(
                    k in parts and isinstance(v, int) and not isinstance(v, bool) and v > 0 for k, v in fw["fixed"].items()):
                _vthrow(f"{loc}.fixed_when.fixed must map parts of its share to positive whole numbers.")
            if "line" in fw and not _nonempty_str(fw["line"]):
                _vthrow(f"{loc}.fixed_when.line must be a non-empty sentence.")
        # VAV-2b2 (R7, owner 2026-11-21 10:25 "1b"): the last working line when the fixed part's count is not 1 ("for {n} {unit}s")
        if "for_count" in w and (not _nonempty_str(w["for_count"]) or "{n}" not in w["for_count"] or not w.get("fixed")):
            _vthrow(f"{loc}.for_count must name {{n}}, on an entry with a fixed part.")


def _validate_not_added_by(nab, ss, loc):
    """VAV-2b2 (ANSWER 16, owner 2026-11-21 15:56 \"2a\") -- `sheet_shares.not_added_by`: the 'not added' sentence by the separate-row
    test that caught the row. Each entry names a share and one of its separate-row tests (by label) once, and either `line` or
    `priced` (+ optional `not_priced`), each naming {share} and {rows}; `called` = [{words (a pattern), name}]."""
    if not isinstance(nab, list) or not nab:
        _vthrow(f"{loc} must be a non-empty list.")
    labels = {(e.get("share"), e.get("label")) for e in ss["separate"].get("extras") or [] if isinstance(e, dict)}
    seen = set()
    for i, e in enumerate(nab):
        w = f"{loc}[{i}]"
        if not isinstance(e, dict) or set(e) - {"share", "label", "line", "priced", "not_priced", "called"} or ("line" in e) == ("priced" in e) \
                or ("not_priced" in e and "priced" not in e):
            _vthrow(f"{w} needs share, label and either line or priced (+ optional not_priced, called).")
        key = (e.get("share"), e.get("label"))
        if key not in labels or key in seen:
            _vthrow(f"{w} must name a separate-row test of that share (sheet_shares.separate.extras), once.")
        seen.add(key)
        for k in ("line", "priced", "not_priced"):
            if k in e:
                _sentence(e, k, w, ("{share}", "{rows}"))
        if "called" in e:
            if not isinstance(e["called"], list) or not e["called"]:
                _vthrow(f"{w}.called must be a non-empty list of {{words, name}}.")
            for j, c in enumerate(e["called"]):
                if not isinstance(c, dict) or set(c) != {"words", "name"} or not _nonempty_str(c["name"]):
                    _vthrow(f"{w}.called entries need exactly words, name.")
                _pattern(c["words"], f"{w}.called[{j}].words")


def _validate_double_count(dc, ss, spec, loc):
    """VAV-2b2 (R10, owner 2026-11-21 10:44 / 10:45 "1 yes 2 ok") -- `sheet_shares.double_count`: the amber block shown when a BACnet / DP
    block (share or full rate, or the plain item) sits beside a DDC block (share or full rate): {heading, ddc: [share / whole keys], with:
    [{blocks: [share / whole keys], families: [families of this config or its sections], part: a part id of the DDC share, line: naming
    {n} (and optionally {s})}]}."""
    ids = {sh.get("id") for sh in ss.get("shares") or [] if isinstance(sh, dict)} | {w.get("key") for w in ss.get("whole") or [] if isinstance(w, dict)}
    known = set(((spec.get("pricing") or {}).get("families") or {}).keys())
    for sec in spec.get("sections") or []:
        if isinstance(sec, dict):
            known |= set(sec.get("families") or [])
    ddc_parts = set()
    for sh in ss.get("shares") or []:
        if isinstance(sh, dict) and sh.get("bcs_of"):
            ddc_parts |= {p.get("id") for p in sh.get("parts") or [] if isinstance(p, dict)}
    if not isinstance(dc, dict) or set(dc) != {"heading", "ddc", "with"} or not _nonempty_str(dc["heading"]):
        _vthrow(f"{loc} needs exactly heading, ddc, with.")
    if not isinstance(dc["ddc"], list) or not dc["ddc"] or not all(k in ids for k in dc["ddc"]):
        _vthrow(f"{loc}.ddc must list share / full-rate keys.")
    if not isinstance(dc["with"], list) or not dc["with"]:
        _vthrow(f"{loc}.with must be a non-empty list.")
    shares_by = {sh.get("id"): sh for sh in ss.get("shares") or [] if isinstance(sh, dict)}
    for w in dc["with"]:
        # VAV-2b2 (A-4, owner 14:46): an optional `anchor` (share ids) in place of `ddc`; `part` is then a part of that share
        anchor = w.get("anchor") if isinstance(w, dict) else None
        if anchor is not None and (not isinstance(anchor, list) or not anchor or not all(a in shares_by for a in anchor)):
            _vthrow(f"{loc}.with anchor must list share ids.")
        parts = ({p.get("id") for a in anchor for p in shares_by[a].get("parts") or [] if isinstance(p, dict)} if anchor is not None else ddc_parts)
        if (not isinstance(w, dict) or set(w) - {"anchor"} != {"blocks", "families", "part", "line"} or not isinstance(w["blocks"], list)
                or not all(k in ids for k in w["blocks"]) or not isinstance(w["families"], list) or not all(f in known for f in w["families"])
                or w["part"] not in parts or not _nonempty_str(w["line"])):
            _vthrow(f"{loc}.with entries need blocks (share / full-rate keys), families, part (a DDC part) and a line ({{n}} = that part's count).")


def _validate_user_addable(ua, spec):
    """VAV-2b1 (owner 2026-11-21 01:07 / 01:09) -- `list_spec.pricing.user_addable`: withdrawn families a list still offers (added by the
    user at full rate), each once, each a member of `withdrawn_families`; `share` (optional) an id of `sheet_shares.shares`; `line`
    (optional, with `share`) the non-empty double-count line."""
    loc = "list_spec.pricing.user_addable"
    pr = spec.get("pricing") or {}
    wd = pr.get("withdrawn_families") or []
    shares = {sh.get("id") for sh in ((pr.get("sheet_shares") or {}).get("shares") or []) if isinstance(sh, dict)}
    if not isinstance(ua, list) or not ua:
        _vthrow(f"{loc} must be a non-empty list.")
    seen = set()
    for u in ua:
        if not isinstance(u, dict) or not set(u) <= {"family", "share", "line"} or u.get("family") not in wd or u.get("family") in seen:
            _vthrow(f"{loc} entries must carry family (a withdrawn family, each once) and optional share / line.")
        seen.add(u["family"])
        if "share" in u and u["share"] not in shares:
            _vthrow(f"{loc}.share must name a share of sheet_shares.")
        if "line" in u and ("share" not in u or not _nonempty_str(u["line"])):
            _vthrow(f"{loc}.line must be a non-empty sentence, with its share.")


def _validate_source_tags(st, spec):
    """VAV-2a2 (B4) -- `list_spec.pricing.source_tags`: attribute id -> the tag a BoQ-stated value carries ("from BoQ"). Display only."""
    loc = "list_spec.pricing.source_tags"
    ids = {d.get("id") for d in (spec.get("attribute_definitions") or []) if isinstance(d, dict)}
    if not isinstance(st, dict) or not st or any(k not in ids or not _nonempty_str(v) for k, v in st.items()):
        _vthrow(f"{loc} must map attributes of this config to non-empty tags.")


def _validate_integrator_cabling(ic, pr):
    """VAV-2a (B5) -- `list_spec.pricing.integrator_cabling`: the cabling family and the box family (families of this config), the two
    inputs (metres per box; the length-check share), the integrator words with their near / not-near windows, the cabling-row word tables,
    the per-metre units and the lines. The inputs being Pricing Input items is the cross-item check (`scope_problems`)."""
    loc = "list_spec.pricing.integrator_cabling"
    if not isinstance(ic, dict) or not (_INTEGRATOR_CABLING_KEYS <= set(ic) <= _INTEGRATOR_CABLING_KEYS | {"zero_rows"}):
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_INTEGRATOR_CABLING_KEYS))}.")
    fams = set((pr.get("families") or {}).keys())
    for k in ("family", "box_family"):
        if ic[k] not in fams:
            _vthrow(f"{loc}.{k} '{ic.get(k)}' is not a family of this config.")
    for k in ("qty_input", "length_input"):
        if not _nonempty_str(ic[k]):
            _vthrow(f"{loc}.{k} must name a Pricing Input.")
    for k in ("integrator_words", "integrator_near_words", "integrator_not_near_words", "cable_words", "conduit_words", "power_words",
              "vav_words", "other_equipment_words"):
        _pattern(ic[k], f"{loc}.{k}")
    for k in ("near_chars", "not_near_chars"):
        if not isinstance(ic[k], int) or isinstance(ic[k], bool) or ic[k] < 1:
            _vthrow(f"{loc}.{k} must be a positive whole number.")
    _word_list(ic["metre_units"], f"{loc}.metre_units")
    _lines_exactly(ic["lines"], _INTEGRATOR_CABLING_LINES, f"{loc}.lines")
    for k in ("priced_separately", "low_length"):
        if "{rows}" not in ic["lines"][k]:
            _vthrow(f"{loc}.lines.{k} must name {{rows}}.")


def _validate_cabling_zero_rows(ic):
    """VAV-2b1 (rule 4, owner 21:47 "a") -- `integrator_cabling.zero_rows`: the line when every cabling row is 0 / blank metres."""
    if "zero_rows" in ic:
        zr = ic["zero_rows"]
        if not isinstance(zr, dict) or set(zr) != {"line"}:
            _vthrow("list_spec.pricing.integrator_cabling.zero_rows needs exactly line.")
        _sentence(zr, "line", "list_spec.pricing.integrator_cabling.zero_rows", ("{rows}",))


def _validate_existing_boxes(eb, pr):
    """VAV-2a (B6) -- `list_spec.pricing.existing_boxes`: the installation family, the kinds (each its own words, block label and factor
    input; a refix kind also the input used when the sheet has a separate dismantling row), the dismantling-row words, the VAV words and
    the lines."""
    loc = "list_spec.pricing.existing_boxes"
    if not isinstance(eb, dict) or set(eb) != _EXISTING_BOXES_KEYS:
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_EXISTING_BOXES_KEYS))}.")
    if eb["install_family"] not in set((pr.get("families") or {}).keys()):
        _vthrow(f"{loc}.install_family '{eb.get('install_family')}' is not a family of this config.")
    _pattern(eb["dismantle_row_words"], f"{loc}.dismantle_row_words")
    _pattern(eb["vav_words"], f"{loc}.vav_words")
    ks = eb["kinds"]
    if not isinstance(ks, list) or not ks:
        _vthrow(f"{loc}.kinds must be a non-empty list.")
    seen = set()
    for i, k in enumerate(ks):
        w = f"{loc}.kinds[{i}]"
        if not isinstance(k, dict) or not ({"id", "words", "label", "factor_input"} <= set(k) <= {"id", "words", "label", "factor_input", "with_row_input"}):
            _vthrow(f"{w} needs id, words, label and factor_input (and optionally with_row_input).")
        if not _nonempty_str(k["id"]) or k["id"] in seen:
            _vthrow(f"{w}.id must be a non-empty, unique string.")
        seen.add(k["id"])
        _pattern(k["words"], f"{w}.words")
        for f in ("label", "factor_input") + (("with_row_input",) if "with_row_input" in k else ()):
            if not _nonempty_str(k[f]):
                _vthrow(f"{w}.{f} must be a non-empty string.")
    _lines_exactly(eb["lines"], _EXISTING_BOXES_LINES, f"{loc}.lines")
    if "{rows}" not in eb["lines"]["with_row"]:
        _vthrow(f"{loc}.lines.with_row must name {{rows}}.")


def vav_sheet_input_ids(pr):
    """VAV-2a: every Pricing Input id the VAV-2a keys of a pricing block read (the combination share; the sheet checks add theirs).
    PURE; [] for a block without them. Read by `extras_input_ids` (the used-by walk) and `scope_problems` (the cross-item check)."""
    if not isinstance(pr, dict):
        return []
    out = []
    cw = pr.get("combination_warning")
    if isinstance(cw, dict) and isinstance(cw.get("share_input"), str) and cw["share_input"]:
        out.append(cw["share_input"])
    oc = pr.get("own_row_check")
    if isinstance(oc, dict):
        out.append(oc.get("threshold_input"))
    ic = pr.get("integrator_cabling")
    if isinstance(ic, dict):
        out += [ic.get("qty_input"), ic.get("length_input")]
    eb = pr.get("existing_boxes")
    if isinstance(eb, dict):
        for k in eb.get("kinds") or []:
            if isinstance(k, dict):
                out += [k.get("factor_input"), k.get("with_row_input")]
    # VAV-2b1 (R9, owner 2026-11-20 15:23 "yes"): the three counts of the shared items (VAVs per controller / sensor / panel)
    ss = pr.get("sheet_shares")
    if isinstance(ss, dict):
        for sh in ss.get("shares") or []:
            if isinstance(sh, dict):
                out += [pt.get("per_input") for pt in (sh.get("parts") or []) if isinstance(pt, dict)]
    seen, res = set(), []
    for i in out:
        if isinstance(i, str) and i and i not in seen:
            seen.add(i)
            res.append(i)
    return res


def _validate_paint_row(pw, spec):
    """DU-3 (Case 8) -- `list_spec.pricing.paint_row`: the painting words (a regular expression), the delegated section and its family the
    row prices as (Misc's Paint), the quantity tolerance (0 < t < 1), the line ({rows}) and the miss line ({why})."""
    loc = "list_spec.pricing.paint_row"
    if not isinstance(pw, dict) or set(pw) != _PAINT_ROW_KEYS:
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_PAINT_ROW_KEYS))}.")
    try:
        re.compile(pw["words"])
    except (re.error, TypeError):
        _vthrow(f"{loc}.words must be a regular expression.")
    secs = [s for s in (spec.get("sections") or []) if isinstance(s, dict) and s.get("id") == pw.get("section")]
    if len(secs) != 1 or not secs[0].get("category_id") or pw.get("family") not in (secs[0].get("families") or []):
        _vthrow(f"{loc}.section must name a delegated section of this config and family one of its families.")
    if not (_is_finite_number(pw["tolerance"]) and 0 < pw["tolerance"] < 1):
        _vthrow(f"{loc}.tolerance must be a number between 0 and 1.")
    _sentence(pw, "line", loc, ("{rows}",))
    _sentence(pw, "miss_line", loc, ("{why}",))


def _validate_code_targets(ct, spec):
    """CAT-2 -- `list_spec.code_targets`: {role: {"attr", "value" | "values"[, "section"]}}. The SHAPE only; each value against
    the catalogue is the gate's (catalogue_gate.code_target_refs, run at every load)."""
    from nirmaan_stack.services.boq_rate_master.catalogue_gate import code_target_refs
    if not isinstance(ct, dict) or not ct or not all(isinstance(r, str) and re.fullmatch(r"[a-z][a-z0-9_]*", r) for r in ct):
        _vthrow("list_spec.code_targets must map snake_case roles to targets.")
    stubs = {s.get("category_id"): {"category_id": s.get("category_id")}
             for s in (spec.get("sections") or []) if isinstance(s, dict) and s.get("category_id")}
    for path, _a, _v, _s, prob in code_target_refs({"list_spec": {**spec, "pricing": {}, "code_targets": ct}}, stubs):
        if prob:
            _vthrow(f"{path}: {prob}.")


def _validate_top_code_targets(cfg):
    """CAT-3b (QR-BUSBAR (a), chat-Claude 2026-11-29 12:40) -- a TOP-LEVEL `code_targets` (an attribute-mode config: no list_spec):
    the same shape as `list_spec.code_targets` without `section`. The SHAPE only; each value is the gate's (STRICT)."""
    if "code_targets" not in cfg:
        return
    from nirmaan_stack.services.boq_rate_master.catalogue_gate import code_target_refs
    ct = cfg["code_targets"]
    if isinstance(cfg.get("list_spec"), dict):
        _vthrow("code_targets: an item-list config names its code targets under list_spec.")
    if not isinstance(ct, dict) or not ct or not all(isinstance(r, str) and re.fullmatch(r"[a-z][a-z0-9_]*", r) for r in ct):
        _vthrow("code_targets must map snake_case roles to targets.")
    for path, _a, _v, _s, prob in code_target_refs({"code_targets": ct}, {}):
        if prob:
            _vthrow(f"{path}: {prob}.")


def _validate_sheet_insulation_retired(si, spec):
    """The RETIRED DU-1 G-3 shape (HVAC v71-v74, kept loadable for a rollback; no check runs on it since DU-3): the DU-1 rules as
    they were -- four regular expressions, the mode, 0 < low < high <= 1, the per-sq.m units and the five lines."""
    loc = "list_spec.pricing.sheet_insulation"
    secs = [s for s in (spec.get("sections") or []) if isinstance(s, dict) and s.get("id") == si.get("section")]
    if len(secs) != 1 or secs[0].get("category_id") != si.get("category") or not secs[0].get("include_when"):
        _vthrow(f"{loc}.section must name this config's delegated section of '{si.get('category')}' that has an include_when toggle.")
    for k in ("duct_words", "insulation_words", "acoustic_words", "doubtful_heading_words"):
        try:
            re.compile(si[k])
        except (re.error, TypeError):
            _vthrow(f"{loc}.{k} must be a regular expression.")
    if si["mode"] not in ("doubtful_only", "all"):
        _vthrow(f"{loc}.mode must be 'doubtful_only' or 'all'.")
    if not (_is_finite_number(si["low"]) and _is_finite_number(si["high"]) and 0 < si["low"] < si["high"] <= 1):
        _vthrow(f"{loc} needs 0 < low < high <= 1.")
    if not isinstance(si["area_units"], list) or not si["area_units"] or not all(_nonempty_str(u) for u in si["area_units"]):
        _vthrow(f"{loc}.area_units must be a non-empty list of unit spellings.")
    if not isinstance(si["lines"], dict) or set(si["lines"]) != _SHEET_INSULATION_LINES_RETIRED:
        _vthrow(f"{loc}.lines needs exactly {', '.join(sorted(_SHEET_INSULATION_LINES_RETIRED))}.")
    for k in _SHEET_INSULATION_LINES_RETIRED:
        _strings_ok(si["lines"], f"{loc}.lines", (k,))


def _validate_derivation_reasons(rs, loc="list_spec.pricing.derivation_reasons"):
    """DU-1 -- `list_spec.pricing.derivation_reasons`: a non-empty list of {why, and exactly one of rule / title}; a title is a
    regular expression matched against a line's title."""
    if not isinstance(rs, list) or not rs:
        _vthrow(f"{loc} must be a non-empty list.")
    for i, r in enumerate(rs):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _DERIVATION_REASON_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if ("rule" in r) == ("title" in r):
            _vthrow(f"{rloc} must carry exactly one of rule / title.")
        _strings_ok(r, rloc, ("why",) + (("rule",) if "rule" in r else ("title",)))
        if "title" in r:
            try:
                re.compile(r["title"])
            except re.error:
                _vthrow(f"{rloc}.title must be a regular expression.")


def _validate_companion_items(rules, by_id, fams, ucls, family_attr):
    """ADP-5d (owner R4; Q3, 2026-10-24) -- `list_spec.pricing.companion_items`: a non-empty list, each naming priceable
    families, the words of the row's own text that call for it, the unit class it is priced on, the item (item attribute
    ids and their values, its family a priceable family that is NOT one of `families` -- a companion of its own family
    would add itself again), the line and the ruling."""
    loc = "list_spec.pricing.companion_items"
    if not isinstance(rules, list) or not rules:
        _vthrow(f"{loc} must be a non-empty list.")
    for i, r in enumerate(rules):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_COMPANION_KEYS - {"rules_page_line"}   # CAT-1: the optional ruled rules-page sentence
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if "rules_page_line" in r:
            _sentence(r, "rules_page_line", rloc)
        if _PRICING_COMPANION_KEYS - set(r):
            _vthrow(f"{rloc} must carry {' / '.join(sorted(_PRICING_COMPANION_KEYS))}.")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must be a non-empty list of priceable families.")
        if not _words_ok(r["words"]):
            _vthrow(f"{rloc}.words must be a non-empty list of phrases.")
        if r["unit_class"] not in ucls:
            _vthrow(f"{rloc}.unit_class must be a unit_classes key.")
        it = r["item"]
        if not isinstance(it, dict) or not it or not all(k in by_id and isinstance(v, str) and v.strip() for k, v in it.items()):
            _vthrow(f"{rloc}.item must map item attribute ids to non-empty values.")
        if it.get(family_attr) not in fams or it.get(family_attr) in r["families"]:
            _vthrow(f"{rloc}.item.{family_attr} must be a priceable family other than the ones it is added to.")
        _strings_ok(r, rloc, ("line", "rule"))


def _validate_refuse_on_unit_class(rules, by_id, choice_attrs, ucls, fams):
    """SLICE 12d-4a (owner D9b) -- `list_spec.pricing.refuse_on_unit_class`: a non-empty list of rules, each
    naming a `unit_classes` key, the FAMILIES it applies to (12d-4aF, REQUIRED: a non-empty list of priceable
    families -- a rule without one is refused by name, because the 12d-4a form that applied to every family
    refused Cladding Only per sq.m against the standing 12c F2 ruling), a CHOICE attribute, the value fragment it
    refuses on, optionally the words that refuse a "not mentioned" answer, the refusal sentence and the ruling."""
    loc = "list_spec.pricing.refuse_on_unit_class"
    if not isinstance(rules, list) or not rules:
        _vthrow(f"{loc} must be a non-empty list.")
    for i, r in enumerate(rules):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_REFUSE_UC_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if {"unit_class", "families", "attr", "value_contains", "refuse", "rule"} - set(r):
            _vthrow(f"{rloc} must carry unit_class / families / attr / value_contains / refuse / rule.")
        if r["unit_class"] not in ucls:
            _vthrow(f"{rloc}.unit_class must be a unit_classes key.")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must be a non-empty list of priceable families (12d-4aF: the rule applies to the listed families only).")
        if r["attr"] not in choice_attrs:
            _vthrow(f"{rloc}.attr must be a choice attribute of this category.")
        vals = by_id[r["attr"]].get("values") or []
        if not isinstance(r["value_contains"], str) or not r["value_contains"].strip() or not any(
            r["value_contains"].lower() in str(v).lower() for v in vals
        ):
            _vthrow(f"{rloc}.value_contains must be a fragment of at least one of the attribute's values.")
        if "words" in r and not _words_ok(r["words"]):
            _vthrow(f"{rloc}.words must be a non-empty list of words.")
        for key in ("refuse", "rule"):
            if not isinstance(r[key], str) or not r[key].strip():
                _vthrow(f"{rloc}.{key} must be a non-empty string.")


def _validate_read_notes(rules, by_id, fams, sku_attrs, numbers):
    """SLICE 12d-4a (owner D8) -- `list_spec.pricing.read_notes`: a non-empty list, each naming priceable
    families, a `text` item attribute the pricing does not read, a regular expression that compiles, an
    optional `unless` value and a line carrying `{match}`."""
    loc = "list_spec.pricing.read_notes"
    if not isinstance(rules, list) or not rules:
        _vthrow(f"{loc} must be a non-empty list.")
    read_by_pricing = set(sku_attrs) | {src for n in numbers.values() for src in (n.get("from") or [])}
    for i, r in enumerate(rules):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_READ_NOTE_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if {"families", "from_attr", "pattern", "line"} - set(r):
            _vthrow(f"{rloc} must carry families / from_attr / pattern / line.")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must list priceable families.")
        fa = r["from_attr"]
        if not isinstance(fa, str) or fa not in by_id or by_id[fa].get("type") != "text" or fa in read_by_pricing:
            _vthrow(f"{rloc}.from_attr must be a text definition the pricing does not read.")
        try:
            re.compile(r["pattern"])
        except (re.error, TypeError):
            _vthrow(f"{rloc}.pattern must be a regular expression.")
        if "unless" in r and (not isinstance(r["unless"], str) or not r["unless"].strip()):
            _vthrow(f"{rloc}.unless must be a non-empty string.")
        if not isinstance(r["line"], str) or "{match}" not in r["line"]:
            _vthrow(f"{rloc}.line must be a string carrying {{match}}.")
_PRICING_FWN_KEYS = {"by_unit_class", "when_words", "rule"}
_PRICING_FWN_WORD_KEYS = {"unit_class", "words", "family"}
_PRICING_VALUE_MAP_KEYS = {"attr", "families", "from", "to", "refuse", "rule", "display"}
_PRICING_VALUE_MAP_REQUIRED = {"attr", "families", "from", "rule"}
# SLICE 12c FINISH (owner F1: "missing thickness -> 9 mm default"). `defaults` cannot express this --
# it requires a CHOICE attribute carrying `allow_none`, and a thickness is a NUMBER read through
# `numbers`. A separate key rather than a widening of `defaults`, because the two differ in what they
# are FOR: `defaults` turns the model's "not mentioned" into a ruled value, while this fills a number
# the row never stated at all. ABSENT => nothing is defaulted and every category is unchanged.
_PRICING_NUMBER_DEFAULT_KEYS = {"value", "families", "rule",
                                # ADP-5d (owner Q5 (b), 2026-10-24): the line one family says instead of `rule`
                                # (the `defaults` precedent) -- the floor grille's, beside the cross-talk's.
                                "rule_by_family"}
# SLICE 12c -- a stated value and a catalogue rung that are the SAME size written to different precision.
# `dp` is the rounding depths to try, in order. ABSENT => nothing resolves and the ladder decides, exactly
# as before. A depth that is not collision-free over a family's rungs is SKIPPED at run time, never
# resolved arbitrarily, so the config cannot make the match order-dependent.
_PRICING_SIZE_MATCH_KEYS = {"dp",
                            # SLICE 12e-2 (owner Q14a): `near` -- after the rounding depths, the NEAREST stocked
                            # rung within this many units of the axis counts as the stated size (31.75 -> 31.7).
                            # SLICE 12e-2 (owner Q17): `below_smallest: "smallest"` -- DECLARES that a stated
                            # value below the smallest rung takes the smallest (the ladder has always done so;
                            # the declaration is what names the ruling on the tab and in the field's line).
                            # Both ABSENT => `resolveSize` and the lines are byte-identical.
                            "near", "below_smallest"}
_PRICING_BELOW_SMALLEST = {"smallest"}
# SLICE 12c-S: the keys one `panel_notes` CLAUSE may carry (see the note-shape check below).
_PRICING_NOTE_CLAUSE_KEYS = {"text", "when_reads", "when_stocked"}


def _note_shape_ok(v):
    """SLICE 12c-S. A panel note is a non-empty string, or a non-empty list of clause objects."""
    if isinstance(v, str):
        return bool(v.strip())
    if not isinstance(v, list) or not v:
        return False
    for c in v:
        if not isinstance(c, dict) or set(c) - _PRICING_NOTE_CLAUSE_KEYS:
            return False
        if not isinstance(c.get("text"), str) or not c["text"].strip():
            return False
        if "when_reads" in c and not isinstance(c["when_reads"], str):
            return False
        if "when_stocked" in c and not isinstance(c["when_stocked"], bool):
            return False
    return True
# SLICE 12c (owner Q8) -- above the top rung, build the value out of TWO OR MORE rungs within `tolerance`.
# ⚠️ `max_layers` BELOW 2 IS REFUSED BY NAME. One layer is what the ordinary ladder already is, so a
# one-layer "composition" is that ladder wearing the tolerance as a disguise -- able to shave a stated
# value DOWN, which is exactly the 26 -> 25 exception the owner refused.
# SLICE 12c FINISH (owner C-R1, 2026-10-04): `cost_key` -- the rate key whose SUM breaks a tie
# that closeness could not: "lowest insulation material cost (cost_insulation of the layers
# summed)". Declared here so no rate name is written in frontend code; ABSENT leaves the
# deterministic fallback deciding, exactly as every composition did before the key existed.
_PRICING_COMPOSE_KEYS = {"attr", "tolerance", "max_layers", "outer_only", "cost_key", "outer_surface"}
# SLICE 12e-5b (owner R7): the closed shapes of `compose.outer_surface`, `choice_text` and `material_text`.
_PRICING_OUTER_SURFACE_KEYS = {"attr", "pipe", "thickness", "girth_step"}
_PRICING_CHOICE_TEXT_KEYS = {"attr", "from_attr", "words", "gauge_pattern", "to_by_gauge", "default_to", "line",
                             "unlisted_line", "rule"}
_PRICING_CHOICE_TEXT_REQUIRED = _PRICING_CHOICE_TEXT_KEYS - {"gauge_pattern", "to_by_gauge"}
_PRICING_MATERIAL_TEXT_KEYS = {"from_attr", "when_family", "map"}
_PRICING_MATERIAL_MAP_KEYS = {"all_of", "to_by_unit_class", "line", "rule"}
# VP-1 (N4, owner ANSWER 3 2026-11-12 13:46): `only_words` (the as-written holds nothing else) and `to_by_size` (the family by size)
_PRICING_MATERIAL_MAP_OPTIONAL_KEYS = {"only_words", "to_by_size"}
_PRICING_COMPOSE_REQUIRED = {"attr", "tolerance", "max_layers"}
_PRICING_OUTER_ONLY_KEYS = {"attr", "value"}
# SLICE 11 (owner ruling, 2026-09-25): a unit may BELONG to a class and still be a DIFFERENT unit of that
# class -- a square foot is an area, but the catalogue quotes per square metre. Such a unit is declared here,
# NEVER in `unit_classes`: a `unit_classes` spelling is a SYNONYM (factor 1, nothing is scaled), and a
# `unit_factors` spelling carries a CONVERSION FACTOR to the class's own unit. The factor converts the RATE,
# never the BoQ's quantity. ABSENT => every row is byte-identical to before this slice.
_PRICING_UNIT_FACTOR_KEYS = {"class", "factor", "word"}


def _norm_unit_spelling(s):
    """The SAME normalisation the frontend reader uses (`itemListPricing.normUnit`): trim, lower-case, strip
    ONE trailing dot, collapse whitespace. Duplicated across the language boundary on purpose -- the client
    reads units and the validator must refuse a spelling the client would resolve twice. ONE trailing dot,
    not every trailing dot, and in the client's own order -- trim, lower, drop the dot, collapse space."""
    return re.sub(r"\s+", " ", re.sub(r"\.$", "", str(s or "").strip().lower()))
# SLICE 6b (owner V1, V4, V5): the panel's control per attribute -- "dropdown" (options from the active SKUs / the
# definition) or "text" (a BoQ measurement). Declared in config, never in code; it sits inside `list_spec.pricing`,
# which the model-side projection (`extraction.build_items_spec`) never reads, so it can never reach the model.
# SLICE 12c FINISH (owner FA8, 2026-10-04): `dropdown_or_other` -- a live dropdown of the values the
# CATALOGUE stocks PLUS an "other" entry for the value the BoQ actually states. A size needs both:
# the options must come from the SKUs (so a new catalogue row is a new option with no code change),
# and an unstocked size must still be typeable, because the ladder, the rounding and the composition
# rules all exist to resolve exactly that. A plain `dropdown` on a size would silently remove the
# only way to say what the document says.
_PANEL_CONTROLS = {"dropdown", "text", "dropdown_or_other"}
# the controls that let a person TYPE: each one must declare what to type (`panel_notes`)
_TYPED_CONTROLS = {"text", "dropdown_or_other"}
# SLICE 9 (owner A-1): `component` -- this SKU attribute is ONE AXIS (1 width, 2 height, 3 depth) of a size the
# row writes as a SINGLE phrase, which CODE splits. ABSENT => the reader is byte-identical to before.
# SLICE 12c FINISH (owner FA8(d)): `inches` -- an inch value on this axis converts to mm instead of
# being refused, and a bare fraction is read as inches. Only for an axis whose catalogue sizes are
# themselves inch-derived; ABSENT keeps the refusal every other axis has always given.
_PRICING_NUMBER_KEYS = {"from", "name", "unit", "square", "ratio", "reject_tokens", "reject_below",
                       "range", "component", "inches",
                       # SLICE 12d-1b (owner T2): `several: "highest"` -- a bare slash list of ANY length
                       # reads as its highest. ABSENT => a list of three or more still refuses (ADP is
                       # byte-identical). The value is closed to the one word the reader implements.
                       "several",
                       # SLICE 12e-2 (owner Q14, 2026-10-10): `inch_mm_alt` -- a SECOND millimetres-per-inch
                       # conversion (25) tried after the exact 25.4 lands on no stocked size at any rounding
                       # depth. Needs `inches: true`. ABSENT => one conversion, as before.
                       "inch_mm_alt",
                       # SLICE 12e-2 (owner P2): `typed_entry: "one_size"` -- a value the PRICER types on this
                       # axis must be ONE size (a number in mm, or an inch form); "40/50" and "two inch"
                       # refuse with one message. The field's line then shows what was typed, the number read
                       # from it and the rung. ABSENT => the reader is byte-identical.
                       "typed_entry",
                       # SLICE 12e-4b (owner F-1, 2026-10-13, "option B"): `near` -- on THIS axis the nearest
                       # stocked size within this distance counts as the stated size (the rule
                       # `size_match.near` declares for a whole category, for one ladder alone). ABSENT =>
                       # the axis resolves exactly as before.
                       "near",
                       # ADP-1 (owner H3 / F1, 2026-10-19): `typed_only` -- `from` names ONE box the PRICER types
                       # into, which is no list_spec definition (so the model is never asked it); `length_from` --
                       # with nothing typed, the length the named TEXT definition (the size as written) states;
                       # `label` -- that box's panel label; `not_stocked` -- the refusal where the family's SKUs in
                       # the row's unit carry no such value; `bare_above_largest: "refuse"` -- on an inches axis, a
                       # bare number whose inch readings all lie above the largest refuses (F-3's sentence).
                       # ABSENT => every reader is byte-identical.
                       "typed_only", "length_from", "label", "not_stocked", "bare_above_largest",
                       # DU-1 (DR17 + NOTE 3, owner 2026-11-13 00:01-00:05 "diameter for round with 'Other...'"): `offered` -- on a
                       # typed_only box the catalogue stocks no value of, the values its dropdown offers (the sheet's own rows);
                       # "Other..." still types any value. ABSENT => the box's options are the catalogue's, as before.
                       "offered",
                       # ADP-2 (owner H7 / Q2, 2026-10-20 "Ok"): `box_side` -- with `length_from`, the typed box is
                       # filled from ONE SIDE of the box the size states (L x W x H, height last, a label winning),
                       # not from the W / H / D axes of a face size, which no existing key can express. ABSENT =>
                       # `length_from` reads exactly as in ADP-1.
                       "box_side",
                       # ADP-3b (owner B1; D1 / D2, 2026-10-20 22:25): `face_side` -- with `length_from`, the typed box is
                       # filled from ONE SIDE of the FACE the size states (W x H, the first two parts, a label deciding
                       # between them), not from a box's L x W x H. ABSENT => `length_from` reads as before.
                       "face_side"}
_PRICING_BOX_SIDES = {"length", "width", "height"}
_PRICING_FACE_SIDES = {"width", "height"}
_PRICING_TYPED_ENTRY = {"one_size"}
# ADP-1: the units a number reader may declare. Closed so a misspelling cannot read silently as mm. "m" is the
# piece length a pricer types in metres (H3); the other three are the units the reader has always understood.
_PRICING_NUMBER_UNITS = {"mm", "nm", "sqm", "m"}
# SLICE 9 (owner A-4): `second_key` -- a second match key beside a family's primary one (a diffuser's OUTER size
# beside its neck). Closed, like every other block here: a misspelled key would ship a silently inert rule.
_PRICING_SECOND_KEY_KEYS = {"families", "primary", "key", "alt_key", "name", "primary_pick"}
_PRICING_PRIMARY_PICKS = {"largest"}
# SLICE 12c-S (OWNER RULING S10, 2026-10-06): `units_not_offered` -- unit classes the PICKER must not
# offer for this family, although the family can price them. It changes NO price: a BoQ row that arrives
# in a hidden unit prices exactly as before. It exists because `double-skin plenum` and `VCD` are
# identical on every axis a generic rule could key on (area SKUs, an area pipeline, a count conversion),
# so the difference between them is knowledge about the product and has to be DECLARED.
_PRICING_FAMILY_KEYS = {"needs", "units", "convert", "units_not_offered"}
_PRICING_UNIT_KEYS = {"needs", "pipelines"}
_PRICING_CONVERT_KEYS = {"to", "needs", "rule", "pipelines", "direct",
                         # ADP-1 (owner H4 / U4): `show_numbers` -- the option's geometry steps write their arithmetic
                         # with the numbers into the working; `name_missing` -- its refusal names only the facts not
                         # stated. Both true or omitted. ABSENT => the working and the refusal are byte-identical.
                         "show_numbers", "name_missing"}
# SLICE 6 (owner S6): `absent_as_none` -- an ABSENT answer is read as NOT MENTIONED, so the default fires on it too
# (declared per attribute; the owner ruled it for UL ONLY, and the config is where that stays).
# ADP-5a (owner 2026-10-22, AC2): `rule_by_family` -- the line a per-family default says on a family whose value
# differs from the others' ("curved grille = with"), beside `by_family`; every family it does not name keeps `rule`.
_PRICING_DEFAULT_KEYS = {"value", "by_family", "rule", "absent_as_none", "rule_by_family"}
# VRF-2b (owner R-BRAND (a), 2026-11-01 02:04): `unlisted` -- a STATED value the attribute does not list (several brands,
# one off the sheet) prices as the default's `value`, its line naming the row's words ({said}).
_PRICING_DEFAULT_KEYS = _PRICING_DEFAULT_KEYS | {"unlisted"}
# VRF-2b (owner RECON 14:40 Q2 "extra_kinds"; QR-2 A): `extra_kinds` -- further item kinds the block prices (VRF's four
# Misc items, the shared hvac_misc_item); `unit_lines` -- a unit spelling priced as its class with a line ("Nos/Ro").
_PRICING_KEYS = _PRICING_KEYS | {"extra_kinds", "unit_lines"}
# VRF-2b (owner R-CONV / R-INPUTS / CFM / Q3): `units` -- a number stated in one of several units, converted to the
# family's own unit through the Pricing Inputs (see `_validate_number_units`).
_PRICING_NUMBER_KEYS = _PRICING_NUMBER_KEYS | {"units"}
_NUMBER_UNITS_KEYS = {"unit_attr", "words", "base", "convert", "refuse_words", "refuse"}
# VRF-3a (owner R-SPLIT-RULE 2026-11-01 12:02, D-8): `compose.above_only` -- only combinations at or above the stated value
# (the two-sided tolerance stays the default, so Insulation is unchanged). `split` (R-SPLIT (a) / (b), D-1 / D-2 / D-3,
# SHAPE Q2 / Q3): on its families a composition becomes separate LINES the panel helper makes (never layers), `stated`
# reads a split the row writes, `conditions` quotes what the row states about the split. See `_validate_split`.
_PRICING_COMPOSE_KEYS = _PRICING_COMPOSE_KEYS | {"above_only"}
_PRICING_KEYS = _PRICING_KEYS | {"split"}
_SPLIT_KEYS = {"families", "stated", "conditions"}
# VRF-3a K2 (owner SET 2026-11-04 17:00 / 17:37 / 17:39 / 18:49; LOT "Refuse + review list"): `per_set` -- the spellings that
# price one Set as one piece (they must also sit in a unit class), the bar and the quantity label, and `counted` (refnets:
# the pieces from the system's unit counts and the BoQ quantity); `lot_units` -- whole-lot spellings that refuse with a line.
_PRICING_KEYS = _PRICING_KEYS | {"per_set", "lot_units"}
_PER_SET_KEYS = {"units", "qty_label", "bar", "counted"}
_COUNTED_KEYS = {"families", "covers", "counts", "tolerance", "bar", "lines"}
_COUNTED_LINES = {"formula", "match", "below", "rounded", "misfit", "counts_missing", "qty_missing", "typed"}
_LOT_KEYS = {"units", "bar", "line"}
# VRF-3b (owner O-5 / O-6 / B / SHEETS 2026-11-03; 2026-11-05 11:30-14:56, boards 12-15): `extras` -- the copper, insulation
# and power / communication cable a unit's price includes, each its OWN line per Nos, priced by its own category's rules
# (Piping / Insulation in this discipline; Electrical's cable read only) at a size banded on the unit's capacity from the
# Pricing Inputs. Shape: `_validate_extras`; the targets and the inputs: `extras_problems` (cross-category, PURE).
_PRICING_KEYS = _PRICING_KEYS | {"extras"}
# VRF-4 (owner 2026-11-06 q1 / q2; R-WS / D-5 "option D" / D-9; R-BRAND (a); BORROWED "option a"): `extras.from_model` (the
# per-item includes and the copied words, read from the MODEL ITEM), `extras.lines.boq_note` (O-5), `extras.cable.
# conductor_attr` / `armour_attr` (Electrical's own ids), `per_set.counted.from_sheet` (refnet unit counts added up from the
# sheet), `defaults.<attr>.unlisted.from_attr` (the model's copied words), `working_standby` (the red bar on W+S words).
_PRICING_KEYS = _PRICING_KEYS | {"working_standby"}
# VP-1 (2026-11-13): `scope` -- the row's scope pick on a category WITHOUT `extras` (owner VR9 / QR-2 Q1 (a); the `extras.scope`
# shape, `_validate_scope`, plus `model_attr`), `blank_unit_refuses` (owner UNIT ruling: no unit -> refused), `sheet_heading_notes`
# (owner VR1: the display line on a row whose headings match, naming the sheet's rows of another category). ABSENT => as before.
_PRICING_KEYS = _PRICING_KEYS | {"scope", "blank_unit_refuses", "sheet_heading_notes"}
# DU-1 (owner 2026-11-15 13:30-13:41 "we need to make sutre that the derivatrion screen captures all th erules" / "a derivation
# coverage check before deployment"; VP-DRV FIX-3): `rule_lines` -- the Derivation tab's lines for rules written in CODE, each naming
# the code rule it states (the frontend `derivationCoverage` fails a code rule without its line and a line naming no code rule);
# `derivation_reasons` (owner 14:33 "2 ok": a "why" on every line, ADP's pattern) -- per line, by its declared rule id or a title
# pattern. Display only: neither is read by pricing or by the model's question. ABSENT => as before.
_PRICING_KEYS = _PRICING_KEYS | {"rule_lines", "derivation_reasons"}
# DU-1 PART B (Ducting): `family_alias_offered` (alias families offered in the kind picker, priced as their target), `no_sku_refusals`
# (a no-SKU item's own sentence by its words, DR13), `sheet_insulation` (the per-sheet duct-insulation check + the G-3 quantity check,
# DR7). Each arrives WITH its shape check below. ABSENT => as before.
_PRICING_KEYS = _PRICING_KEYS | {"family_alias_offered", "no_sku_refusals", "sheet_insulation"}
# DU-3 (Case 8, owner 2026-11-16 15:44; QR-1 Q5 (a) 18:06): `paint_row` -- a duct-painting row in the 00380 context priced as Misc Paint
_PRICING_KEYS = _PRICING_KEYS | {"paint_row"}
# DU-3 (Case 5 / Case 4): `row_refusals` (own words that leave the row unpriced) and `partial_insulation` (part-length insulation not added)
_PRICING_KEYS = _PRICING_KEYS | {"row_refusals", "partial_insulation"}
# DU-3 (QR-2 Q1 (b), owner 21:19): `two_insulations` -- two insulations on one duct row: the whole-duct one priced, the second by hand
_PRICING_KEYS = _PRICING_KEYS | {"two_insulations"}
# VAV-2a (B9, owner 2026-11-19 12:49 / 12:55 "option b" / 12:59 "50%"): `combination_warning` -- the warning on a row whose lines other than
# the box come to more than a Pricing Input share of the box's own rate. Display only. ABSENT => as before.
_PRICING_KEYS = _PRICING_KEYS | {"combination_warning"}
_COMBINATION_WARNING_KEYS = {"box_families", "share_input", "line", "input_missing"}
_COMBINATION_WARNING_OPTIONAL = {"line_one", "heading", "names"}
# VAV-2a (B3 / B4 / QR-C1, owner 2026-11-18 23:32; QR-3a / QR-4 (a) 2026-11-19 00:57; 01:23 rate-only; QR-C1 (a) 13:31): `own_row_check`;
# (B5, owner 23:14 / 23:18; 01:29 / 01:34 / 01:39; 12:37-12:55): `integrator_cabling`; (B6, owner 23:49; mockup screen 4): `existing_boxes`.
# Each arrives WITH its shape check below and runs only on a BoQ row. ABSENT => as before.
_PRICING_KEYS = _PRICING_KEYS | {"own_row_check", "integrator_cabling", "existing_boxes"}
_OWN_ROW_CHECK_KEYS = {"threshold_input", "box_words", "existing_words", "artefact_words", "cable_words", "vav_words", "metre_units",
                       "count_units", "extras", "lines"}
_OWN_ROW_CHECK_LINES = {"not_added", "double_count", "rate_only", "attr_changed", "threshold_missing"}
_OWN_ROW_CHECK_LINES_OPTIONAL = {"double_count_unread", "rate_only_some"}
_OWN_ROW_EXTRA_KEYS = {"label", "target", "words"}
_OWN_ROW_EXTRA_OPTIONAL = {"needs_vav", "not_words", "near_words", "near_chars", "not_near_words", "not_near_chars", "presence_only"}
_INTEGRATOR_CABLING_KEYS = {"family", "box_family", "qty_input", "length_input", "integrator_words", "integrator_near_words",
                            "integrator_not_near_words", "near_chars", "not_near_chars", "cable_words", "conduit_words", "power_words",
                            "vav_words", "other_equipment_words", "metre_units", "lines"}
_INTEGRATOR_CABLING_LINES = {"added", "priced_separately", "low_length", "input_missing"}
_EXISTING_BOXES_KEYS = {"install_family", "kinds", "dismantle_row_words", "vav_words", "lines"}
_EXISTING_BOXES_LINES = {"priced", "with_row", "alone", "input_missing"}
_PAINT_ROW_KEYS = {"words", "section", "family", "tolerance", "line", "miss_line"}
# VAV-2a2 (B1 / B2 / B3 / B4; owner R1 / R2 / QR-3c (a) / R3 / R4): `band_from` -- the band worked out from the airflow or the inlet size
# (never picked); `source_tags` -- a BoQ-stated field's tag ("from BoQ"). Each arrives WITH its shape check. ABSENT => as before.
_PRICING_KEYS = _PRICING_KEYS | {"band_from", "source_tags"}
_BAND_FROM_KEYS = {"attr", "families", "airflow_attr", "inlet_attr", "bands", "edge", "inlet_table", "mm_per_inch", "group", "tags", "lines"}
_BAND_FROM_TAGS = {"boq", "range_max", "inlet", "typed_cfm", "typed_inlet"}
_BAND_FROM_LINES = {"crosses", "inlet", "mm", "both_typed", "none_row", "none_typed", "above", "inlet_above", "not_size", "not_cfm"}
# DU-2 (owner 2026-11-15 23:29 finding a; 23:57 R-NOTE-ORDER): `family_alias_needs` (the attributes an alias family reads -- its target's
# conversions needing others are not used for it, their boxes not shown), `no_sku_refuse_default` (the re-file sentence for a no-SKU
# item no `no_sku_refusals` entry names). Each arrives WITH its shape check below. ABSENT => as before.
_PRICING_KEYS = _PRICING_KEYS | {"family_alias_needs", "no_sku_refuse_default"}
# VAV-2b1 (owner 2026-11-20 14:18 - 18:44): `sheet_shares` -- the shared items of a VAV sheet (BACnet controller / DP sensor / DDC panel
# shares, per sheet, each its own line); `withdrawn_families` -- families no list offers per box any more. Each arrives WITH its shape check.
_PRICING_KEYS = _PRICING_KEYS | {"sheet_shares", "withdrawn_families"}
# VAV-2b1 (owner 2026-11-21 01:07 / 01:09): `user_addable` -- withdrawn families a list still offers, added by the user at full rate.
_PRICING_KEYS = _PRICING_KEYS | {"user_addable"}
# VAV-2b2 (R16, owner 2026-11-21 12:33 / 12:34 "agree on all 3" / 12:36 "a"): `claims_filed` -- the rows filed under Misc / Sensors the VAV
# helper claims (services/boq_rate_master/vav_claims.py). VAV Box ONLY: refused on any other category.
_PRICING_KEYS = _PRICING_KEYS | {"claims_filed", "add_group", "family_units_label"}


def _validate_add_group(ag, spec):
    """VAV-2b2 (R13 / R12 / R14, owner 2026-11-21 10:40 / 10:41 "1a 2a" / 10:50) -- `list_spec.pricing.add_group`: ONE add button
    (`label`) for the delegated sections it names (two or more, each a section of this config with a category), the heading their items
    carry, and optional one-click `combos` (a label and two or more {section, family} of those sections, each family offered there)."""
    loc = "list_spec.pricing.add_group"
    secs = {s.get("id"): s for s in spec.get("sections") or [] if isinstance(s, dict) and s.get("category_id")}
    if not isinstance(ag, dict) or not {"label", "heading", "sections"} <= set(ag) <= {"label", "heading", "sections", "combos"}:
        _vthrow(f"{loc} needs label, heading, sections (combos optional).")
    if not _nonempty_str(ag["label"]) or not _nonempty_str(ag["heading"]):
        _vthrow(f"{loc}.label and .heading must be non-empty strings.")
    if not isinstance(ag["sections"], list) or len(ag["sections"]) < 2 or len(set(ag["sections"])) != len(ag["sections"]) \
            or not all(x in secs for x in ag["sections"]):
        _vthrow(f"{loc}.sections must name two or more delegated sections of this config, each once.")
    for c in ag.get("combos") or []:
        if not isinstance(c, dict) or set(c) != {"label", "adds"} or not _nonempty_str(c["label"]) or not isinstance(c["adds"], list) \
                or len(c["adds"]) < 2:
            _vthrow(f"{loc}.combos entries need a label and two or more adds.")
        for a in c["adds"]:
            if not isinstance(a, dict) or set(a) != {"section", "family"} or a["section"] not in ag["sections"] \
                    or a["family"] not in (secs[a["section"]].get("families") or []):
                _vthrow(f"{loc}.combos adds must be a family offered by one of the grouped sections.")


def _validate_family_units_label(fl, spec):
    """VAV-2b2 (R11) -- `list_spec.pricing.family_units_label`: an own family -> the unit words its add-list entry shows ("per VAV")."""
    fams = set(((spec.get("pricing") or {}).get("families") or {}).keys())
    if not isinstance(fl, dict) or not fl or not all(k in fams and _nonempty_str(v) for k, v in fl.items()):
        _vthrow("list_spec.pricing.family_units_label must map families of this config to non-empty unit words.")
_CLAIMS_CATEGORIES = {"hvac_vav_box"}
_CLAIM_KIND_KEYS = {"id", "item", "share", "own_row_extra", "existing_boxes", "words", "not_words", "prices", "line"}


def _validate_claims_filed(cf, spec, category_id):
    """VAV-2b2 (R16) -- `list_spec.pricing.claims_filed`: {categories: {category_id: its label}, note: the sentence with {category} and
    {item}, kinds: [{id, item} + exactly one test: share (an id of sheet_shares.shares) / own_row_extra ("integrator" or an own_row_check
    extra's label) / existing_boxes (true; needs existing_boxes) / words (a pattern, optional not_words)]}. Only on hvac_vav_box."""
    loc = "list_spec.pricing.claims_filed"
    if category_id not in _CLAIMS_CATEGORIES:
        _vthrow(f"{loc} is allowed on VAV Box only (owner 2026-11-21 12:33: other categories only as exceptions).")
    pr = spec.get("pricing") or {}
    if not isinstance(cf, dict) or set(cf) != {"categories", "note", "kinds"}:
        _vthrow(f"{loc} needs exactly categories, note, kinds.")
    cats = cf["categories"]
    if not isinstance(cats, dict) or not cats or any(not _nonempty_str(k) or not _nonempty_str(v) for k, v in cats.items()):
        _vthrow(f"{loc}.categories must map category ids to non-empty labels.")
    if category_id in cats:
        _vthrow(f"{loc}.categories must not name the claiming category itself.")
    if not _nonempty_str(cf["note"]) or "{category}" not in cf["note"] or "{item}" not in cf["note"]:
        _vthrow(f"{loc}.note must be a sentence carrying {{category}} and {{item}}.")
    shares = {x.get("id") for x in ((pr.get("sheet_shares") or {}).get("shares") or []) if isinstance(x, dict)}
    extras = {x.get("label") for x in ((pr.get("own_row_check") or {}).get("extras") or []) if isinstance(x, dict)}
    kinds = cf["kinds"]
    if not isinstance(kinds, list) or not kinds:
        _vthrow(f"{loc}.kinds must be a non-empty list.")
    seen = set()
    for k in kinds:
        tests = [t for t in ("share", "own_row_extra", "existing_boxes", "words") if isinstance(k, dict) and t in k]
        if (not isinstance(k, dict) or not set(k) <= _CLAIM_KIND_KEYS or not _nonempty_str(k.get("id")) or not _nonempty_str(k.get("item"))
                or k["id"] in seen or len(tests) != 1):
            _vthrow(f"{loc}.kinds entries need a unique id, an item and exactly one test.")
        seen.add(k["id"])
        t = tests[0]
        if t == "share" and k["share"] not in shares:
            _vthrow(f"{loc}.kinds share must name a share of sheet_shares.")
        if t == "own_row_extra" and k["own_row_extra"] != "integrator" and k["own_row_extra"] not in extras:
            _vthrow(f"{loc}.kinds own_row_extra must be 'integrator' or an own_row_check extra's label.")
        if t == "existing_boxes" and (k["existing_boxes"] is not True or not pr.get("existing_boxes")):
            _vthrow(f"{loc}.kinds existing_boxes must be true, with existing_boxes declared.")
        pz = k.get("prices")
        wholes = {w.get("key") for w in ((pr.get("sheet_shares") or {}).get("whole") or []) if isinstance(w, dict)}
        secs = {x.get("id") for x in (spec.get("sections") or []) if isinstance(x, dict)}
        if not isinstance(pz, dict) or not pz or not set(pz) <= {"whole", "family", "section"} or (("whole" in pz) == ("family" in pz)):
            _vthrow(f"{loc}.kinds prices must name a full-rate block (whole) or one item (family, optional section).")
        if "whole" in pz and (pz["whole"] not in wholes or "section" in pz):
            _vthrow(f"{loc}.kinds prices.whole must be a key of sheet_shares.whole.")
        if "family" in pz and "section" not in pz and pz["family"] not in (pr.get("families") or {}):
            _vthrow(f"{loc}.kinds prices.family must be a family of this config (or of its section).")
        if "section" in pz and pz["section"] not in secs:
            _vthrow(f"{loc}.kinds prices.section must be a section of this config.")
        if "line" in k and not _nonempty_str(k["line"]):
            _vthrow(f"{loc}.kinds line must be a non-empty sentence.")
        if t == "words":
            for w in ("words", "not_words"):
                if w in k:
                    try:
                        re.compile(k[w])
                    except (re.error, TypeError):
                        _vthrow(f"{loc}.kinds {w} must be a valid pattern.")
_SHEET_SHARES_KEYS = {"reading", "count", "shares", "separate", "labels", "lines"}
_SHEET_SHARES_READING = {"controller_attr", "by_others_attr", "dp_attr", "values", "yes"}
_SHEET_SHARES_VALUES = {"ddc_inclusive", "ddc", "bacnet", "controller"}
_SHEET_SHARES_LABELS = {"vavs", "count_suffix", "typed", "typed_supply", "typed_install", "amount_typed", "tag_helper", "tag_user", "from_sheet",
                        "typed_by_you", "changed_by_you", "from_input", "worked_out", "need_vavs", "no_sku", "per_box"}
_SHEET_SHARES_LINES = {"not_added", "check", "ddc_not_inclusive", "by_others", "rate_only", "blank_rows", "zero_row"}
_SHEET_SHARES_LINES_OPTIONAL = {"not_box_row"}
# VAV-2c1 (R2 / R4, owner 2026-11-22 10:48 / 10:51): the full-rate block's own "type the number" line; the VAVs box on a separate row
_SHEET_SHARES_LABELS_OPTIONAL = {"cost_word", "vavs_calculator", "need_vavs_whole", "vavs_per_unit"}
_SHARE_KEYS = {"id", "label", "heading", "add_label", "parts", "item"}
_SHARE_OPTIONAL = {"bcs_of", "replaces", "replaces_line"}
_SHARE_PART_KEYS = {"id", "label", "per_label", "per_input", "sku"}
_SHARE_SEPARATE_KEYS = {"share", "label", "words"}
_SHARE_SEPARATE_OPTIONAL = {"needs_vav", "not_words", "near_words", "near_chars", "not_near_words", "not_near_chars", "item_first", "not_integrator_rows",
                            "controls_vav_words"}
# DU-3 (R1 the 90% rule + R2 which rows count, owner 2026-11-16 16:33 / 16:37 / 16:38; QR-1 Q1 / Q3 / Q4 18:06): the G-3 keys
# (acoustic_words, doubtful_heading_words, mode, high, low) and lines (dropped, added, unpriced, missing_doubtful) are RETIRED.
_SHEET_INSULATION_KEYS = {"category", "section", "duct_words", "insulation_words", "plain_heading_words", "never_words", "surface_words",
                          "preamble_chars", "area_units", "length_units", "threshold_input", "lines"}
_SHEET_INSULATION_LINES = {"covered", "double_count", "ratio", "threshold_missing"}
# the RETIRED DU-1 G-3 shape (HVAC v71-v74): still accepted so a historical asset stays loadable (a rollback); the panel runs NO sheet
# check on it (pricingSheetHelper reads only the shape with `threshold_input`) -- v75 and later carry the shape above
_SHEET_INSULATION_KEYS_RETIRED = {"category", "section", "duct_words", "insulation_words", "acoustic_words", "doubtful_heading_words",
                                  "mode", "high", "low", "area_units", "lines"}
_SHEET_INSULATION_LINES_RETIRED = {"dropped", "ratio", "added", "unpriced", "missing_doubtful"}
_GAUGE_KEYS = {"families", "mm", "standard_mm", "by_size", "lines"}
_GAUGE_LINES = {"gauge_wins", "standard", "between", "thinner", "thicker", "size_table", "no_size", "several_band", "several_none"}
# DU-3: bare_number (R4 a bare 16-30 = that gauge), labour_any_gauge (R6 a labour row: the duct type decides), own_row (R7 the row's own
# single gauge wins over a several-gauge answer) -- each optional; absent = the rule does not run
_GAUGE_LINES_OPTIONAL = {"thicker_by_family", "existing_any_gauge", "bare_number", "labour_any_gauge", "own_row"}
_RULE_LINE_KEYS = {"rule", "title", "detail"}
_DERIVATION_REASON_KEYS = {"rule", "title", "why"}
# VP-1 (G7): `typed_dn` on a one-size typed reader -- a typed "DN 50" is 50 mm. ABSENT => a typed DN refuses, as before.
_PRICING_NUMBER_KEYS = _PRICING_NUMBER_KEYS | {"typed_dn"}
# DU-1 (Ducting DR2 / DR3 / DR4 / DR12): `gauge` -- a sheet-gauge axis (see `_validate_gauge`). ABSENT => the reader as before.
_PRICING_NUMBER_KEYS = _PRICING_NUMBER_KEYS | {"gauge"}
# CAT-1 (CAT-D0 D8; owner 2026-11-26 01:14 "2 ok"): a number reader's ruled rules-page sentence (ADP's square neck), shown as written
_PRICING_NUMBER_KEYS = _PRICING_NUMBER_KEYS | {"rules_page_line"}
_EXTRAS_OPTIONAL_KEYS = {"from_model"}
_EXTRAS_OPTIONAL_LINES = {"boq_note"}
_EXTRAS_FROM_MODEL_KEYS = {"includes", "yes", "copper_size", "insulation_thickness", "cable_spec", "comm_words", "length"}
# VRF-5 (owner R1 18:14-18:21 + SAFEGUARD; R4-R8; ANSWER 4-6, 9; F2): `extras.accessories` (each its own line on the unit, the
# quantity from the BoQ else a Pricing Inputs default), `extras.safeguard` (where the BoQ states an inclusion decides it; the
# own-row rule), `extras.folded` (a further item on a unit row that is no extra: a note point), `extras.scope` (supply only /
# installation only, the uplift input); `from_model.accessory_includes` / `scope`; the F2 / accessory words in `lines`;
# `defaults.<attr>.below_smallest` (R2) and `unlisted.several_rule` (R5); `lot_units.bar_by_unit` (the per-HP bar title).
_EXTRAS_OPTIONAL_KEYS = _EXTRAS_OPTIONAL_KEYS | {"accessories", "safeguard", "folded", "scope"}
_EXTRAS_OPTIONAL_LINES = _EXTRAS_OPTIONAL_LINES | {"cable_words_default", "cable_words_boq", "length_range", "acc_from", "acc_default_needed",
                                                   "acc_working", "acc_label_item", "acc_label_qty"}
_EXTRAS_OPTIONAL_PLACEHOLDERS = {"cable_words_default": ["{said}", "{spec}", "{boq}"], "cable_words_boq": ["{list}"],
                                 "length_range": ["{a}", "{b}", "{v}"], "acc_working": ["{what}", "{q}", "{S}", "{I}"], "acc_label_qty": ["{unit}"]}
_EXTRAS_FROM_MODEL_KEYS = _EXTRAS_FROM_MODEL_KEYS | {"accessory_includes", "scope"} | {"armoured", "length_by_item"}
_ACCESSORY_KEYS = {"id", "label", "title", "roles", "unit_word"}
_ACCESSORY_OPTIONAL_KEYS = {"family", "choice", "electrical", "bands", "input"}
_ACCESSORY_ELECTRICAL_KEYS = {"category", "discipline", "item_attr", "qty_attr", "label", "template", "rating_key"}
_SAFEGUARD_KEYS = {"where_suffix", "wording_suffix", "qty_suffix", "row_value", "own_row", "lines"}
_SAFEGUARD_LINES = {"review_title": [], "added": ["{label}", "{where}"], "excluded": ["{label}", "{where}", "{rows}"]}
_SCOPE_KEYS = {"options", "supply_only", "install_only", "uplift_input", "title", "lines"}
_SCOPE_LINES = {"supply_only_note": [], "install_only_note": ["{pct}"], "install_only_line": ["{title}", "{rate}", "{pct}", "{figure}"],
                "no_install": ["{title}"], "uplift_missing": []}
_PRICING_DEFAULT_KEYS = _PRICING_DEFAULT_KEYS | {"below_smallest"}
_LOT_OPTIONAL_KEYS = {"bar_by_unit"}
_WORKING_STANDBY_KEYS = {"attr", "words", "bar"}
_EXTRAS_KEYS = {"roles", "band_unit", "row_class", "includes", "pipe_bands", "power_bands", "comm_input",
                "copper_length_input", "cable_length_input", "copper", "insulation", "cable", "lines"}
_EXTRAS_INCLUDE_IDS = ("copper", "insulation", "power", "comm")
_EXTRAS_LINES = {"includes_title", "heading_tail", "from_copper", "from_insulation", "from_cable",
                 "title_copper_supply", "title_copper_return", "title_ins_supply", "title_ins_return", "title_power",
                 "title_comm", "label_pipe_size", "label_thickness", "label_spec", "label_length", "label_count",
                 "tag_default", "tag_picked", "tag_boq", "tag_follows", "tag_assumed", "follows_size", "typed_note",
                 "size_needed_no_size", "size_needed_no_default", "size_needed_unread", "size_needed_copper", "no_default",
                 "spec_needed", "not_stocked", "length_needed", "count_needed", "cable_note", "not_loaded", "not_priced",
                 "rules_piping", "rules_insulation", "working_rate", "working_nos", "working_count", "removed_note",
                 # VRF-3b K1b (owner ANSWER 2): the catalogue-wide choice boxes
                 "label_family", "label_cladding", "label_conductor", "label_armour", "label_cores", "label_sqmm", "choice_not_stocked"}
_EXTRAS_PLACEHOLDERS = {"follows_size": ["{x}"], "typed_note": ["{typed}", "{used}"], "size_needed_no_default": ["{size}"],
                        "size_needed_unread": ["{typed}"], "no_default": ["{size}"], "not_stocked": ["{spec}"],
                        "not_loaded": ["{rules}"], "working_rate": ["{s}", "{i}"], "working_nos": ["{len}", "{S}", "{I}"],
                        "choice_not_stocked": ["{value}", "{what}"],
                        "working_count": ["{n}", "{S}", "{I}"]}


# VRF-6 (owner rulings 2026-11-08 / 09; team 10:41-10:45; pre-VRF-6 13:02-13:45) -- every key OPTIONAL, each refused by name when
# malformed: `extras.prepare` (the reading rules applied before pricing), `extras.two_capacities`, the cable / length words in
# `lines`; per accessory `qty_per_size` (gas kg = HP), `follow_unit_brand`, `builtin`, `choice.first_words / model_attr /
# read_notes`, and an `electrical` accessory found BY ATTRIBUTES (`match`) with its rating from an HP `schedule`;
# `safeguard.match / control_wiring / note_wins` and the own-row `categories` rule; `scope.conflict / supply_row`;
# `split.stated_times / split_over_top / pair_first / many_line`.
_EXTRAS_OPTIONAL_KEYS = _EXTRAS_OPTIONAL_KEYS | {"prepare", "two_capacities"}
_EXTRAS_PATTERN_LINES = ("length_cable_words", "length_pipe_words", "drain_cable_words", "drain_cable_note_words", "power_cable_words")
_EXTRAS_OPTIONAL_LINES = _EXTRAS_OPTIONAL_LINES | set(_EXTRAS_PATTERN_LINES) | {"length_per_item", "cable_kind_always", "drain_cable_line"} \
    | {"length_default", "armour_note", "armoured_value"}
_EXTRAS_OPTIONAL_PLACEHOLDERS = dict(_EXTRAS_OPTIONAL_PLACEHOLDERS, drain_cable_line=["{said}"], length_default=["{item}", "{n}"])
_ACCESSORY_OPTIONAL_KEYS = _ACCESSORY_OPTIONAL_KEYS | {"qty_per_size", "follow_unit_brand", "builtin", "note_words"}
_ACCESSORY_ELECTRICAL_MATCH_KEYS = {"category", "discipline", "item_attr", "qty_attr", "label", "match", "schedule"}
_CHOICE_OPTIONAL_KEYS = {"first_words", "model_attr", "read_notes", "conflict"}
_SAFEGUARD_OPTIONAL_KEYS = {"match", "control_wiring", "note_wins", "own_row_always", "words_suffix"}
_OWN_ROW_OPTIONAL_KEYS = {"categories", "category_words", "category_not_families"}
_SCOPE_OPTIONAL_KEYS = {"conflict", "supply_row", "install_only_normal"}
_SPLIT_KEYS = _SPLIT_KEYS | {"stated_times", "split_over_top", "pair_first", "many_line"}
_PREPARE_KEYS = {"spaced_decimal", "family_by_unit", "same_as_outdoor", "row_cooling", "family_words", "attr_words"}

# VRF-7 (owner rulings 2026-11-10 01:30-01:53, from the VRF-6 review) -- every key OPTIONAL, each refused by name when malformed:
# `prepare.discharge_words / heat_words / armour_words / implied_includes / stated_setup`, `family_words[].unless`;
# `safeguard.own_row_always / words_suffix`; per accessory `note_words`, `electrical.match.step_up_note`, `choice.conflict`;
# `from_model.armoured / length_by_item`; the lines `length_default` / `armour_note` / `armoured_value`.
_PREPARE_KEYS = _PREPARE_KEYS | {"discharge_words", "heat_words", "armour_words", "implied_includes", "stated_setup"}

# VRF-8 (owner rulings 2026-11-10 13:56-15:05, from the VRF-7 review) -- every key OPTIONAL, each refused by name when malformed:
# `prepare.feeder_length / breaker_words / connection_only / mode_nearest / install_follows / repeated_size / several_types /
# unit_words / missing_answers / tfa_outdoor / first_make_close`; an implied include's `only_blank` / `not_words` / role "any";
# `safeguard.verified_quotes`, `note_wins.line_silent`; `scope.supply_heading`; `split.stated_not_stocked`; the remote's
# `choice.conflict.both_line / pairs / head`; the lines `drain_cable_line_silent` / `drain_cable_row_line`; a question's `required`.
_PREPARE_KEYS = _PREPARE_KEYS | {"feeder_length", "breaker_words", "connection_only", "mode_nearest", "install_follows", "repeated_size",
                                 "several_types", "unit_words", "missing_answers", "tfa_outdoor", "first_make_close"}
_SAFEGUARD_OPTIONAL_KEYS = _SAFEGUARD_OPTIONAL_KEYS | {"verified_quotes"}
_SCOPE_OPTIONAL_KEYS = _SCOPE_OPTIONAL_KEYS | {"supply_heading"}
_SPLIT_KEYS = _SPLIT_KEYS | {"stated_not_stocked"}
_EXTRAS_OPTIONAL_LINES = _EXTRAS_OPTIONAL_LINES | {"drain_cable_line_silent", "drain_cable_row_line"}
_EXTRAS_OPTIONAL_PLACEHOLDERS = dict(_EXTRAS_OPTIONAL_PLACEHOLDERS, drain_cable_line_silent=["{said}"], drain_cable_row_line=["{said}", "{rows}"])
_LIST_DEF_KEYS = _LIST_DEF_KEYS | {"required"}

# VRF-9 (the VRF-8 review S1-S7, owner rulings R1-R4 2026-11-11 00:36-00:43, ANSWER 2 S8-S10) -- every key OPTIONAL, each refused by
# name when malformed: `prepare.family_refusals / not_includes / tfa_capacity / row_family`, `several_types.typed`,
# `feeder_length.every_module`; `scope.always_note / any_level / always_both`; `safeguard.exact_quotes`;
# `per_set.counted.defined`; `lot_units.calculator_refuses`.
_PREPARE_KEYS = _PREPARE_KEYS | {"family_refusals", "not_includes", "tfa_capacity", "row_family"}
_SCOPE_OPTIONAL_KEYS = _SCOPE_OPTIONAL_KEYS | {"always_note", "any_level", "always_both", "panel_pick", "lines_follow"}
# VP-1 (N1): a PRICING-LEVEL scope names the question carrying the row's scope answer (VRF's lives in extras.from_model.scope)
_SCOPE_OPTIONAL_KEYS = _SCOPE_OPTIONAL_KEYS | {"model_attr"}
# VAV-2c2 (R3 a, owner 2026-11-23 13:46): `chosen_lines` -- the scope notes for a scope the user or the Calculator chose (no "BoQ says");
# (R1 / R2, owner 2026-11-23 13:52 - 13:57, 2026-11-24 00:18 - 01:25): `rule` -- the scope rule (frontend scopeRule.ts). Both OPTIONAL.
_SCOPE_OPTIONAL_KEYS = _SCOPE_OPTIONAL_KEYS | {"chosen_lines", "rule"}
_SCOPE_RULE_KEYS = {"item_words", "install_start", "supply_start", "supply_of", "existing_words", "by_others", "install_only_words",
                    "supply_only_words", "box_families", "install_family", "threshold_input", "notes"}
_SCOPE_RULE_OPTIONAL = {"needs_installing"}
_SCOPE_RULE_NOTES = {"A": (), "B": (), "C": ("{n}",), "C_qty": ("{n}", "{q_inst}", "{q_box}"), "D": ("{n}",), "E": ("{rows}",),
                     "E_qty": ("{q_inst}", "{q_box}", "{row_list}"), "F": ("{said}",), "G": ("{reason}",), "words_supply_only": ()}
_SCOPE_RULE_SAID = {"existing", "refix", "by_others", "install_only"}
# VAV-2c3 (R5 F3 / F4, chat-Claude's calls under the owner's 2026-11-23 13:46 word): `scope.calculator_scope_box_only` (true: the Calculator's
# Supply only shows the Scope box line alone) and `scope.rule.install_row_texts` (an installation row's own wording of the box-row notes it
# carries; frontend scopeRule.INSTALL_ROW_TEXT_PATHS, each with the placeholders of the text it replaces). Both OPTIONAL.
_SCOPE_OPTIONAL_KEYS = _SCOPE_OPTIONAL_KEYS | {"calculator_scope_box_only"}
_SCOPE_RULE_OPTIONAL = _SCOPE_RULE_OPTIONAL | {"install_row_texts"}
# VAV-2c3 FIX-2 (owner 2026-11-24 19:53 / 20:00): `defaults.<attr>.note` (D1: the field's "... (assumed)" note when the default is taken),
# `pricing.chain_values` (A1 / A2 / B2-1: answers set from the row's own words before pricing, `_validate_chain_values`), `pricing.blank_unit_bar`
# (B2-3: the orange bar on a no-unit row the default unit prices), `scope.rule.install_heading_not` (E: note B where the nearest heading starts
# with installation work and these supply words are absent), `sheet_shares.whole[].fixed_when` (B2-2: the row's words fix more parts). All OPTIONAL.
_PRICING_DEFAULT_KEYS = _PRICING_DEFAULT_KEYS | {"note"}
_PRICING_KEYS = _PRICING_KEYS | {"chain_values", "blank_unit_bar"}
_SCOPE_RULE_OPTIONAL = _SCOPE_RULE_OPTIONAL | {"install_heading_not"}
# VAV-FIX (S1, owner 2026-11-20 17:53 "a"; 2026-11-25 00:37): `defaults.<attr>.boq_rows_only` -- the default applies to BoQ rows only: where
# there is no row (the Calculator) its `absent_as_none` is not read, so the field starts blank (frontend itemListPricing.boqRowsOnlyDefaultsOff).
# OPTIONAL; true or false; true only beside `absent_as_none: true` (with nothing to switch off it would say nothing).
_PRICING_DEFAULT_KEYS = _PRICING_DEFAULT_KEYS | {"boq_rows_only"}
_CHAIN_VALUE_KEYS = {"id", "attr", "words", "when", "value", "line"}
_CHAIN_VALUE_OPTIONAL = {"families", "section", "unless", "from_attr", "not_if_row_has"}
_INSTALL_ROW_TEXTS = {"sheet_shares.lines.blank_rows": ("{n}",), "integrator_cabling.lines.priced_separately": ("{rows}", "{prices}", "{that_row}", "{does}"),
                      "sheet_shares.labels.per_box": (), "sheet_shares.labels.typed": ()}
# VAV-2c2 (R3 h): the Calculator's own "type the number of VAVs" lines (no sheet there)
_SHEET_SHARES_LABELS_OPTIONAL = _SHEET_SHARES_LABELS_OPTIONAL | {"need_vavs_calculator", "need_vavs_whole_calculator"}
_SAFEGUARD_OPTIONAL_KEYS = _SAFEGUARD_OPTIONAL_KEYS | {"exact_quotes"}
_LOT_OPTIONAL_KEYS = _LOT_OPTIONAL_KEYS | {"calculator_refuses"}


def _pattern(p, where):
    if not _nonempty_str(p):
        _vthrow(f"{where} must be a non-empty pattern.")
    try:
        re.compile(p)
    except re.error as exc:
        _vthrow(f"{where} is not a valid pattern ({exc}).")


def _sentence(d, key, where, needs=()):
    if not isinstance(d, dict) or not _nonempty_str(d.get(key)):
        _vthrow(f"{where}.{key} must be a non-empty sentence.")
    for ph in needs:
        if ph not in d[key]:
            _vthrow(f"{where}.{key} must name {ph}.")


def _validate_prepare(pp, pr, fams, loc):
    """VRF-6 -- `extras.prepare`: the reading rules a BoQ row's model items pass through before pricing. Each named family is
    priced here, each attribute is a list_spec question, each pattern compiles, each line names what it fills in."""
    if not isinstance(pp, dict) or not pp or set(pp) - _PREPARE_KEYS:
        _vthrow(f"{loc} must be an object of {', '.join(sorted(_PREPARE_KEYS))} (unknown: {', '.join(sorted(set(pp or {}) - _PREPARE_KEYS)) or '-'}).")
    if "spaced_decimal" in pp and (not isinstance(pp["spaced_decimal"], dict) or set(pp["spaced_decimal"]) != {"attr"} or not _nonempty_str(pp["spaced_decimal"]["attr"])):
        _vthrow(f"{loc}.spaced_decimal needs exactly attr.")
    for n, fb in enumerate(pp.get("family_by_unit") or []):
        w = f"{loc}.family_by_unit[{n}]"
        if not isinstance(fb, dict) or set(fb) != {"family", "unit_class", "to", "line"}:
            _vthrow(f"{w} needs exactly family, unit_class, to and line.")
        if fb["family"] not in fams or fb["to"] not in fams:
            _vthrow(f"{w}: family and to must be families this category prices.")
        if fb["unit_class"] not in (pr.get("unit_classes") or {}):
            _vthrow(f"{w}.unit_class '{fb['unit_class']}' is not a unit class of this category.")
        _sentence(fb, "line", w)
    if "same_as_outdoor" in pp:
        so, w = pp["same_as_outdoor"], f"{loc}.same_as_outdoor"
        if not isinstance(so, dict) or not ({"words", "attr", "outdoor_family", "line"} <= set(so) <= {"words", "attr", "outdoor_family", "line", "also_attr"}):
            _vthrow(f"{w} needs words, attr, outdoor_family and line (and optionally also_attr).")
        _pattern(so["words"], f"{w}.words")
        if so["outdoor_family"] not in fams:
            _vthrow(f"{w}.outdoor_family '{so['outdoor_family']}' is not a family this category prices.")
        _sentence(so, "line", w, ("{brand}",))
    if "row_cooling" in pp:
        rc, w = pp["row_cooling"], f"{loc}.row_cooling"
        if not isinstance(rc, dict) or set(rc) != {"attr", "words", "line"} or not isinstance(rc["words"], dict) or not rc["words"]:
            _vthrow(f"{w} needs exactly attr, words (value -> pattern) and line.")
        for v, pat in rc["words"].items():
            _pattern(pat, f"{w}.words['{v}']")
        _sentence(rc, "line", w, ("{row}", "{heading}", "{value}"))
    for n, fw in enumerate(pp.get("family_words") or []):
        w = f"{loc}.family_words[{n}]"
        if not isinstance(fw, dict) or not ({"family", "words", "line"} <= set(fw) <= {"family", "words", "line", "from", "in", "unless"}):
            _vthrow(f"{w} needs family, words and line (and optionally from / in / unless).")
        if "unless" in fw:
            _pattern(fw["unless"], f"{w}.unless")
        if fw["family"] not in fams or any(f not in fams for f in fw.get("from") or []):
            _vthrow(f"{w}: family and from must be families this category prices.")
        if fw.get("in", "row") not in ("row", "heading", "both", "parent"):
            _vthrow(f"{w}.in must be row, heading, both or parent.")
        _pattern(fw["words"], f"{w}.words")
        _sentence(fw, "line", w, ("{said}",))
    for n, aw in enumerate(pp.get("attr_words") or []):
        w = f"{loc}.attr_words[{n}]"
        if not isinstance(aw, dict) or not ({"attr", "value", "families", "words", "line"} <= set(aw) <= {"attr", "value", "families", "words", "line", "in", "unless_row"}):
            _vthrow(f"{w} needs attr, value, families, words and line (and optionally in / unless_row).")
        if not isinstance(aw["families"], list) or not aw["families"] or any(f not in fams for f in aw["families"]):
            _vthrow(f"{w}.families must list families this category prices.")
        if aw.get("in", "row") not in ("row", "heading", "both"):
            _vthrow(f"{w}.in must be row, heading or both.")
        _pattern(aw["words"], f"{w}.words")
        if "unless_row" in aw:
            _pattern(aw["unless_row"], f"{w}.unless_row")
        _sentence(aw, "line", w, ("{said}",))
    _validate_prepare_vrf7(pp, fams, loc)
    _validate_prepare_vrf8(pp, fams, loc)
    _validate_prepare_vrf9(pp, pr, fams, loc)


def _validate_prepare_vrf7(pp, fams, loc):
    """VRF-7 -- the reading rules the VRF-6 review asked for (owner 2026-11-10): a stated discharge, the heat-pump wordings, the
    armour safety net, the implied includes (an optional remote, an individual controller), a stated module setup."""
    def fam_list(v, w):
        if not isinstance(v, list) or not v or any(f not in fams for f in v):
            _vthrow(f"{w} must list families this category prices.")
    if "discharge_words" in pp:
        d, w = pp["discharge_words"], f"{loc}.discharge_words"
        if not isinstance(d, dict) or set(d) != {"attr", "families", "words", "line"} or not _nonempty_str(d.get("attr")) \
                or not isinstance(d.get("words"), dict) or not d["words"]:
            _vthrow(f"{w} needs exactly attr, families, words (value -> pattern) and line.")
        fam_list(d["families"], f"{w}.families")
        for v, pat in d["words"].items():
            _pattern(pat, f"{w}.words['{v}']")
        _sentence(d, "line", w, ("{said}", "{where}", "{value}"))
    if "heat_words" in pp:
        h, w = pp["heat_words"], f"{loc}.heat_words"
        if not isinstance(h, dict) or not ({"attr", "value", "families", "words", "line"} <= set(h) <= {"attr", "value", "families", "words", "line", "unless_row"}) \
                or not _nonempty_str(h.get("attr")) or not _nonempty_str(h.get("value")):
            _vthrow(f"{w} needs attr, value, families, words and line (and optionally unless_row).")
        fam_list(h["families"], f"{w}.families")
        _pattern(h["words"], f"{w}.words")
        if "unless_row" in h:
            _pattern(h["unless_row"], f"{w}.unless_row")
        _sentence(h, "line", w, ("{said}", "{value}"))
    if "armour_words" in pp:
        a, w = pp["armour_words"], f"{loc}.armour_words"
        keys = {"words", "cable_words", "comm_words", "attrs", "yes", "line"}
        if not isinstance(a, dict) or not (keys <= set(a) <= keys | {"not_words"}) or not isinstance(a.get("attrs"), dict) \
                or set(a["attrs"]) != {"power", "comm"} or not all(_nonempty_str(v) for v in a["attrs"].values()) or not _nonempty_str(a.get("yes")):
            _vthrow(f"{w} needs words, cable_words, comm_words, attrs (power / comm -> question), yes and line (and optionally not_words).")
        for k in ("words", "cable_words", "comm_words", "not_words"):
            if k in a:
                _pattern(a[k], f"{w}.{k}")
        _sentence(a, "line", w, ("{label}", "{said}"))
    for n, ii in enumerate(pp.get("implied_includes") or []):
        w = f"{loc}.implied_includes[{n}]"
        # VRF-8: optionally `only_blank` (true) and `not_words` (a pattern); role "any" and an empty line only with only_blank
        base = {"question", "words", "role", "yes", "line"}
        if not isinstance(ii, dict) or not (base <= set(ii) <= base | {"only_blank", "not_words"}) or not _nonempty_str(ii.get("question")) \
                or ii.get("role") not in ("indoor", "outdoor", "any") or not _nonempty_str(ii.get("yes")) \
                or (ii.get("role") == "any" and ii.get("only_blank") is not True):
            _vthrow(f"{w} needs exactly question, words, role (indoor / outdoor), yes and line.")
        if "only_blank" in ii and ii["only_blank"] is not True:
            _vthrow(f"{w}.only_blank must be true (leave it out otherwise).")
        if "not_words" in ii:
            _pattern(ii["not_words"], f"{w}.not_words")
        _pattern(ii["words"], f"{w}.words")
        if ii.get("line") == "" and ii.get("only_blank") is True:
            continue
        _sentence(ii, "line", w, ("{said}",))
    if "stated_setup" in pp:
        ss, w = pp["stated_setup"], f"{loc}.stated_setup"
        if not isinstance(ss, dict) or set(ss) != {"attr", "family", "min_each", "line", "not_stocked"} or not _nonempty_str(ss.get("attr")):
            _vthrow(f"{w} needs exactly attr, family, min_each, line and not_stocked.")
        if ss["family"] not in fams:
            _vthrow(f"{w}.family '{ss['family']}' is not a family this category prices.")
        _pattern(ss["min_each"], f"{w}.min_each")
        if re.compile(ss["min_each"]).groups < 2:
            _vthrow(f"{w}.min_each must capture the count and the size (two groups).")
        _sentence(ss, "line", w, ("{said}", "{layers}"))
        _sentence(ss, "not_stocked", w, ("{said}", "{missing}"))


def _validate_prepare_vrf9(pp, pr, fams, loc):
    """VRF-9 -- Fan Coil refusals (R4), includes that are not that include (R2 BMS cables / R3 civil supports), the TFA capacity (S7)
    and a family read from the row's own words where none was told (S9 gas / S10 frame). Each shape exact, each pattern compiles,
    each family priced here, each line names what it fills in."""
    def shape(d, w, need, opt=()):
        if not isinstance(d, dict) or not (set(need) <= set(d) <= set(need) | set(opt)):
            _vthrow(f"{w} needs exactly {', '.join(sorted(need))}" + (f" (and optionally {', '.join(sorted(opt))})" if opt else "") + ".")

    def listed(k):
        v = pp[k]
        if not isinstance(v, list) or not v:
            _vthrow(f"{loc}.{k} must be a non-empty list.")
        return v

    if "family_refusals" in pp:
        for n, d in enumerate(listed("family_refusals")):
            w = f"{loc}.family_refusals[{n}]"
            shape(d, w, ("words", "refusal"))
            _pattern(d["words"], f"{w}.words")
            if not _nonempty_str(d["refusal"]):
                _vthrow(f"{w}.refusal must be a non-empty sentence.")
    if "not_includes" in pp:
        for n, d in enumerate(listed("not_includes")):
            w = f"{loc}.not_includes[{n}]"
            shape(d, w, ("question", "words", "no", "line"), ("unless", "role"))
            for k in ("question", "no"):
                if not _nonempty_str(d[k]):
                    _vthrow(f"{w}.{k} must be a non-empty string.")
            _pattern(d["words"], f"{w}.words")
            if "unless" in d:
                _pattern(d["unless"], f"{w}.unless")
            if "role" in d and d["role"] not in ("indoor", "outdoor"):
                _vthrow(f"{w}.role must be indoor or outdoor.")
            _sentence(d, "line", w, ("{label}", "{said}"))
    if "tfa_capacity" in pp:
        d, w = pp["tfa_capacity"], f"{loc}.tfa_capacity"
        shape(d, w, ("family", "words", "hp_words", "line"))
        if d["family"] not in fams:
            _vthrow(f"{w}.family '{d['family']}' is not a family this category prices.")
        _pattern(d["words"], f"{w}.words")
        _pattern(d["hp_words"], f"{w}.hp_words")
        if re.compile(d["hp_words"]).groups < 1:
            _vthrow(f"{w}.hp_words must capture 1 group(s).")
        _sentence(d, "line", w, ("{said}",))
    if "row_family" in pp:
        classes = set((pr or {}).get("unit_classes") or {})
        for n, d in enumerate(listed("row_family")):
            w = f"{loc}.row_family[{n}]"
            shape(d, w, ("family", "words", "line"), ("not_words", "unit_classes"))
            if d["family"] not in fams:
                _vthrow(f"{w}.family '{d['family']}' is not a family this category prices.")
            _pattern(d["words"], f"{w}.words")
            if "not_words" in d:
                _pattern(d["not_words"], f"{w}.not_words")
            if "unit_classes" in d and (not isinstance(d["unit_classes"], list) or not d["unit_classes"] or any(u not in classes for u in d["unit_classes"])):
                _vthrow(f"{w}.unit_classes must list unit classes this config declares.")
            _sentence(d, "line", w, ("{said}",))


def _validate_prepare_vrf8(pp, fams, loc):
    """VRF-8 -- the reading rules the VRF-7 review asked for (owner 2026-11-10 13:56-15:05): the feeder length, breaker (if
    required), interconnections, the nearer heading on mode, install-only following its supply row, the repeated size, several unit
    types, missing answers, TFA + its outdoor unit, the first make too big. Each shape exact, each pattern compiles, each line names
    what it fills in."""
    def shape(d, w, need, opt=()):
        if not isinstance(d, dict) or not (set(need) <= set(d) <= set(need) | set(opt)):
            _vthrow(f"{w} needs exactly {', '.join(sorted(need))}" + (f" (and optionally {', '.join(sorted(opt))})" if opt else "") + ".")

    def texts(d, w, ks):
        for k in ks:
            if not _nonempty_str(d.get(k)):
                _vthrow(f"{w}.{k} must be a non-empty string.")

    def groups(pat, n, w):
        _pattern(pat, w)
        if re.compile(pat).groups < n:
            _vthrow(f"{w} must capture {n} group(s).")

    if "feeder_length" in pp:
        d, w = pp["feeder_length"], f"{loc}.feeder_length"
        shape(d, w, ("words", "attr", "line"), ("every_module",))
        if "every_module" in d and d["every_module"] is not True:
            _vthrow(f"{w}.every_module must be true (leave it out otherwise).")
        groups(d["words"], 1, f"{w}.words")
        texts(d, w, ("attr",))
        _sentence(d, "line", w, ("{said}", "{n}"))
    if "breaker_words" in pp:
        d, w = pp["breaker_words"], f"{loc}.breaker_words"
        shape(d, w, ("question", "yes", "no", "words", "ec_words", "line_both", "line_ec_only"))
        texts(d, w, ("question", "yes", "no"))
        _pattern(d["words"], f"{w}.words")
        _pattern(d["ec_words"], f"{w}.ec_words")
        _sentence(d, "line_both", w, ("{said}", "{ec}"))
        _sentence(d, "line_ec_only", w, ("{ec}",))
    if "connection_only" in pp:
        d, w = pp["connection_only"], f"{loc}.connection_only"
        shape(d, w, ("words", "questions", "no", "line"))
        _pattern(d["words"], f"{w}.words")
        if not isinstance(d["questions"], dict) or not d["questions"] or not all(_nonempty_str(v) for v in d["questions"].values()):
            _vthrow(f"{w}.questions must map includes to their Yes / No questions.")
        texts(d, w, ("no",))
        _sentence(d, "line", w, ("{label}", "{said}"))
    if "mode_nearest" in pp:
        d, w = pp["mode_nearest"], f"{loc}.mode_nearest"
        shape(d, w, ("attr", "families", "cool", "heat", "cool_words", "heat_words", "line"))
        texts(d, w, ("attr", "cool", "heat"))
        if not isinstance(d["families"], list) or not d["families"] or any(f not in fams for f in d["families"]):
            _vthrow(f"{w}.families must list families this category prices.")
        _pattern(d["cool_words"], f"{w}.cool_words")
        _pattern(d["heat_words"], f"{w}.heat_words")
        _sentence(d, "line", w, ("{near}", "{far}", "{value}"))
    if "install_follows" in pp:
        d, w = pp["install_follows"], f"{loc}.install_follows"
        shape(d, w, ("scope_values", "attrs", "line"))
        for k in ("scope_values", "attrs"):
            if not isinstance(d[k], list) or not d[k] or not all(_nonempty_str(v) for v in d[k]):
                _vthrow(f"{w}.{k} must be a non-empty list of names.")
        _sentence(d, "line", w, ("{row}", "{make}"))
    if "repeated_size" in pp:
        d, w = pp["repeated_size"], f"{loc}.repeated_size"
        shape(d, w, ("attr", "words", "line"))
        texts(d, w, ("attr",))
        groups(d["words"], 2, f"{w}.words")
        _sentence(d, "line", w, ("{kept}", "{other}"))
    if "unit_words" in pp:
        uw, w = pp["unit_words"], f"{loc}.unit_words"
        if not isinstance(uw, dict) or not uw or any(f not in fams for f in uw):
            _vthrow(f"{w} must map families this category prices to patterns.")
        for f, pat in uw.items():
            _pattern(pat, f"{w}['{f}']")
    if "several_types" in pp:
        d, w = pp["several_types"], f"{loc}.several_types"
        shape(d, w, ("note_max", "refusal"), ("typed",))
        if "typed" in d and d["typed"] is not True:
            _vthrow(f"{w}.typed must be true (leave it out otherwise).")
        if not isinstance(d["note_max"], int) or isinstance(d["note_max"], bool) or d["note_max"] <= 0:
            _vthrow(f"{w}.note_max must be a positive whole number.")
        texts(d, w, ("refusal",))
        if "unit_words" not in pp:
            _vthrow(f"{w} needs prepare.unit_words (the words naming each unit type).")
    if "missing_answers" in pp:
        d, w = pp["missing_answers"], f"{loc}.missing_answers"
        shape(d, w, ("exclude_words",))
        _pattern(d["exclude_words"], f"{w}.exclude_words")
    if "tfa_outdoor" in pp:
        d, w = pp["tfa_outdoor"], f"{loc}.tfa_outdoor"
        shape(d, w, ("words", "hp_words", "outdoor_family", "line"))
        _pattern(d["words"], f"{w}.words")
        groups(d["hp_words"], 1, f"{w}.hp_words")
        if d["outdoor_family"] not in fams:
            _vthrow(f"{w}.outdoor_family '{d['outdoor_family']}' is not a family this category prices.")
        _sentence(d, "line", w, ("{said}", "{hp}"))
    if "first_make_close" in pp:
        d, w = pp["first_make_close"], f"{loc}.first_make_close"
        shape(d, w, ("attr", "from_attr", "default", "line_next", "line_default"))
        texts(d, w, ("attr", "from_attr", "default"))
        _sentence(d, "line_next", w, ("{first}", "{make}"))
        _sentence(d, "line_default", w, ("{first}", "{make}"))


def _validate_vrf6_extras(ex, pr, fams, loc):
    """VRF-6 -- the extras-level keys (`prepare`, `two_capacities`, the pattern lines)."""
    lines = ex.get("lines") or {}
    for k in _EXTRAS_PATTERN_LINES:
        if k in lines:
            _pattern(lines[k], f"{loc}.lines.{k}")
    if "prepare" in ex:
        _validate_prepare(ex["prepare"], pr, fams, f"{loc}.prepare")
    if "two_capacities" in ex:
        tc, w = ex["two_capacities"], f"{loc}.two_capacities"
        if not isinstance(tc, dict) or set(tc) != {"words", "refusal", "line"} or not _nonempty_str(tc.get("refusal")):
            _vthrow(f"{w} needs exactly words, refusal and line.")
        _pattern(tc["words"], f"{w}.words")
        if re.compile(tc["words"]).groups < 2:
            _vthrow(f"{w}.words must capture the number and the unit (two groups).")
        _sentence(tc, "line", w, ("{list}",))


def _validate_extras(ex, pr, fams):
    """VRF-3b -- `list_spec.pricing.extras`, the SHAPE. The roles name families priced here; the band units are units of
    the capacity reader; the row class is a unit class; the include ids are the four, insulation needing copper; each band
    table rises and only its LAST band may be open (max null); every input / target / line is present. The targets and
    the Pricing Inputs are checked against the catalogue by `extras_problems`."""
    loc = "list_spec.pricing.extras"
    if not isinstance(ex, dict) or not (_EXTRAS_KEYS <= set(ex) <= _EXTRAS_KEYS | _EXTRAS_OPTIONAL_KEYS):
        missing = sorted(_EXTRAS_KEYS - set(ex or {})) if isinstance(ex, dict) else []
        extra = sorted(set(ex or {}) - _EXTRAS_KEYS - _EXTRAS_OPTIONAL_KEYS) if isinstance(ex, dict) else []
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_EXTRAS_KEYS))} (missing: {', '.join(missing) or '-'}; unknown: {', '.join(extra) or '-'}).")
    roles = ex["roles"]
    if not isinstance(roles, dict) or not roles:
        _vthrow(f"{loc}.roles must name at least one family.")
    for f, r in roles.items():
        if f not in fams:
            _vthrow(f"{loc}.roles names '{f}', which is not a family this category prices.")
        if r not in ("indoor", "outdoor"):
            _vthrow(f"{loc}.roles['{f}'] must be 'indoor' or 'outdoor'.")
    rd = ((pr.get("numbers") or {}).get("capacity") or {}).get("units") or {}
    known_units = set((rd.get("words") or {}).keys())
    bu = ex["band_unit"]
    if not isinstance(bu, dict) or set(bu) != {"indoor", "outdoor"}:
        _vthrow(f"{loc}.band_unit needs exactly indoor and outdoor.")
    for k, u in bu.items():
        if u not in known_units:
            _vthrow(f"{loc}.band_unit.{k} '{u}' is not a unit of the capacity reader ({', '.join(sorted(known_units)) or 'none'}).")
    if ex["row_class"] not in (pr.get("unit_classes") or {}):
        _vthrow(f"{loc}.row_class '{ex['row_class']}' is not a unit class of this category.")
    inc = ex["includes"]
    if not isinstance(inc, list) or [i.get("id") if isinstance(i, dict) else None for i in inc] != list(_EXTRAS_INCLUDE_IDS):
        _vthrow(f"{loc}.includes must list {', '.join(_EXTRAS_INCLUDE_IDS)}, in that order.")
    for i in inc:
        if not _nonempty_str(i.get("label")) or set(i) - {"id", "label", "needs", "needs_line"}:
            _vthrow(f"{loc}.includes '{i.get('id')}' needs a label (and only needs / needs_line besides).")
        if "needs" in i and (i["needs"] not in _EXTRAS_INCLUDE_IDS or i["needs"] == i["id"] or not _nonempty_str(i.get("needs_line"))):
            _vthrow(f"{loc}.includes '{i['id']}'.needs must name another include, with a needs_line.")
    if next((i.get("needs") for i in inc if i["id"] == "insulation"), None) != "copper":
        _vthrow(f"{loc}.includes: insulation must need copper (owner: insulation sits on the copper lines).")
    for tbl in ("pipe_bands", "power_bands"):
        t = ex[tbl]
        if not isinstance(t, dict) or set(t) != {"indoor", "outdoor"}:
            _vthrow(f"{loc}.{tbl} needs exactly indoor and outdoor.")
        for side, bands in t.items():
            if not isinstance(bands, list) or not bands:
                _vthrow(f"{loc}.{tbl}.{side} must be a non-empty list of bands.")
            last = None
            for n, b in enumerate(bands):
                if not isinstance(b, dict) or set(b) != {"max", "input"} or not _nonempty_str(b.get("input")):
                    _vthrow(f"{loc}.{tbl}.{side}[{n}] needs exactly max and input.")
                mx = b["max"]
                if mx is None:
                    if n != len(bands) - 1:
                        _vthrow(f"{loc}.{tbl}.{side}[{n}]: only the last band may be open (max null).")
                    continue
                if isinstance(mx, bool) or not isinstance(mx, (int, float)) or mx <= 0 or (last is not None and mx <= last):
                    _vthrow(f"{loc}.{tbl}.{side}[{n}].max must be a number above the band before it.")
                last = mx
    for k in ("comm_input", "copper_length_input", "cable_length_input"):
        if not _nonempty_str(ex[k]):
            _vthrow(f"{loc}.{k} must name a Pricing Input.")
    for k, need in (("copper", {"category", "family", "size_attr"}),
                    ("insulation", {"category", "family", "attrs", "thickness_attr", "size_attr"}),
                    ("cable", {"category", "discipline", "attrs", "cores_attr", "size_attr", "label"})):
        t = ex[k]
        # VRF-4 B2: the cable may name Electrical's own conductor / armour attribute ids (each one of its `attrs`)
        opt = {"conductor_attr", "armour_attr"} if k == "cable" else set()
        if not isinstance(t, dict) or not (need <= set(t) <= need | opt):
            _vthrow(f"{loc}.{k} needs exactly {', '.join(sorted(need))}" + (f" (and optionally {', '.join(sorted(opt))})." if opt else "."))
        for kk in (need - {"attrs"}) | (set(t) & opt):
            if not _nonempty_str(t[kk]):
                _vthrow(f"{loc}.{k}.{kk} must be a non-empty string.")
        for kk in set(t) & opt:
            if not isinstance(t.get("attrs"), dict) or t[kk] not in t["attrs"]:
                _vthrow(f"{loc}.{k}.{kk} '{t[kk]}' must be one of its attrs ({', '.join(sorted((t.get('attrs') or {}).keys()))}).")
        if "attrs" in need and (not isinstance(t["attrs"], dict) or not all(isinstance(v, str) for v in t["attrs"].values())):
            _vthrow(f"{loc}.{k}.attrs must map attribute ids to string values.")
    lines = ex["lines"]
    if (not isinstance(lines, dict) or not (_EXTRAS_LINES <= set(lines) <= _EXTRAS_LINES | _EXTRAS_OPTIONAL_LINES)
            or not all(_nonempty_str(v) for v in lines.values())):
        _vthrow(f"{loc}.lines needs exactly {len(_EXTRAS_LINES)} non-empty sentences ({', '.join(sorted(_EXTRAS_LINES - set(lines or {}))) or 'unknown keys'}).")
    if "boq_note" in lines and "{list}" not in lines["boq_note"]:
        _vthrow(f"{loc}.lines.boq_note must name {{list}} (the includes the model read).")
    if "from_model" in ex:
        _validate_extras_from_model(ex["from_model"], f"{loc}.from_model")
    for k, phs in _EXTRAS_PLACEHOLDERS.items():
        for ph in phs:
            if ph not in lines[k]:
                _vthrow(f"{loc}.lines.{k} must name {ph}.")
    for k, phs in _EXTRAS_OPTIONAL_PLACEHOLDERS.items():
        for ph in phs:
            if k in lines and ph not in lines[k]:
                _vthrow(f"{loc}.lines.{k} must name {ph}.")
    acc_ids = []
    if "accessories" in ex:
        acc_ids = _validate_accessories(ex["accessories"], fams, f"{loc}.accessories")
    if "safeguard" in ex:
        _validate_safeguard(ex["safeguard"], list(_EXTRAS_INCLUDE_IDS) + acc_ids, f"{loc}.safeguard")
    if "folded" in ex:
        fo = ex["folded"]
        if not isinstance(fo, dict) or set(fo) != {"title", "none_line", "other_line"} or not all(_nonempty_str(fo[k]) for k in fo) or "{family}" not in fo["other_line"]:
            _vthrow(f"{loc}.folded needs exactly title, none_line and other_line (naming {{family}}).")
    if "scope" in ex:
        _validate_scope(ex["scope"], f"{loc}.scope")
    _validate_vrf6_extras(ex, pr, fams, loc)
    fm = ex.get("from_model") if isinstance(ex.get("from_model"), dict) else {}
    if set((fm.get("accessory_includes") or {})) - set(acc_ids):
        _vthrow(f"{loc}.from_model.accessory_includes names an accessory the config does not declare ({', '.join(sorted(set(fm['accessory_includes']) - set(acc_ids)))}).")


def _validate_bands(bands, where):
    if not isinstance(bands, list) or not bands:
        _vthrow(f"{where} must be a non-empty list of bands.")
    last = None
    for n, b in enumerate(bands):
        if not isinstance(b, dict) or set(b) != {"max", "input"} or not _nonempty_str(b.get("input")):
            _vthrow(f"{where}[{n}] needs exactly max and input.")
        mx = b["max"]
        if mx is None:
            if n != len(bands) - 1:
                _vthrow(f"{where}[{n}]: only the last band may be open (max null).")
            continue
        if isinstance(mx, bool) or not isinstance(mx, (int, float)) or mx <= 0 or (last is not None and mx <= last):
            _vthrow(f"{where}[{n}].max must be a number above the band before it.")
        last = mx


def _validate_accessories(accs, fams, loc):
    """VRF-5 (owner R1, ANSWER 4 / 6) -- `extras.accessories`: each accessory a unique id (never one of the four), a label and a
    title, the unit roles that carry it, the word of its quantity's unit, and EXACTLY ONE of: a family priced here (by VRF's own
    rules), or an `electrical` target (another discipline, read only; the item text built from the band's rating). Its default:
    a band table (`bands`, per role) or one flat input. A `choice` sets one attribute from words. Returns the ids."""
    if not isinstance(accs, list) or not accs:
        _vthrow(f"{loc} must be a non-empty list.")
    ids = []
    for n, a in enumerate(accs):
        w = f"{loc}[{n}]"
        if not isinstance(a, dict) or not (_ACCESSORY_KEYS <= set(a) <= _ACCESSORY_KEYS | _ACCESSORY_OPTIONAL_KEYS):
            _vthrow(f"{w} needs {', '.join(sorted(_ACCESSORY_KEYS))} (and optionally {', '.join(sorted(_ACCESSORY_OPTIONAL_KEYS))}).")
        if not all(_nonempty_str(a[k]) for k in ("id", "label", "title", "unit_word")):
            _vthrow(f"{w}: id, label, title and unit_word must be non-empty strings.")
        if a["id"] in _EXTRAS_INCLUDE_IDS or a["id"] in ids:
            _vthrow(f"{w}: id '{a['id']}' is one of the four or repeats.")
        ids.append(a["id"])
        if not isinstance(a["roles"], list) or not a["roles"] or set(a["roles"]) - {"indoor", "outdoor"}:
            _vthrow(f"{w}.roles must list indoor and / or outdoor.")
        if ("family" in a) == ("electrical" in a):
            _vthrow(f"{w} must carry exactly one of family / electrical.")
        if "family" in a and a["family"] not in fams:
            _vthrow(f"{w}.family '{a['family']}' is not a family this category prices.")
        if "electrical" in a and isinstance(a["electrical"], dict) and "match" in a["electrical"]:
            # VRF-6 (team rule 2026-11-09): the item found BY ITS ATTRIBUTES in the target's catalogue, rated by the HP schedule
            e = a["electrical"]
            strs = _ACCESSORY_ELECTRICAL_MATCH_KEYS - {"match", "schedule"}
            if not (_ACCESSORY_ELECTRICAL_MATCH_KEYS <= set(e) <= _ACCESSORY_ELECTRICAL_MATCH_KEYS | {"alias", "fill"}) or not all(_nonempty_str(e[k]) for k in strs):
                _vthrow(f"{w}.electrical (by attributes) needs {', '.join(sorted(_ACCESSORY_ELECTRICAL_MATCH_KEYS))} (and optionally alias / fill).")
            m = e["match"]
            if not isinstance(m, dict) or not ({"attrs", "rating_attr", "step_up_line"} <= set(m) <= {"attrs", "rating_attr", "step_up_line", "kind", "name_words", "step_up_note"}) \
                    or not isinstance(m["attrs"], dict) or not m["attrs"] or not all(isinstance(k, str) and isinstance(v, str) for k, v in m["attrs"].items()) \
                    or not _nonempty_str(m["rating_attr"]):
                _vthrow(f"{w}.electrical.match needs attrs (attribute -> value), rating_attr and step_up_line (and optionally kind / name_words).")
            if "name_words" in m:
                _pattern(m["name_words"], f"{w}.electrical.match.name_words")
            _sentence(m, "step_up_line", f"{w}.electrical.match", ("{want}", "{item}"))
            if "step_up_note" in m:
                # VRF-7 (A6): the step up as a review note, with the unit's HP
                _sentence(m, "step_up_note", f"{w}.electrical.match", ("{hp}", "{want}", "{got}"))
            sch = e["schedule"]
            if not isinstance(sch, list) or not sch:
                _vthrow(f"{w}.electrical.schedule must be a non-empty list of rows.")
            last = None
            for k, row in enumerate(sch):
                if not isinstance(row, dict) or set(row) != {"max", "input"} or not _nonempty_str(row.get("input")) \
                        or isinstance(row.get("max"), bool) or not isinstance(row.get("max"), (int, float)) or row["max"] <= 0 or (last is not None and row["max"] <= last):
                    _vthrow(f"{w}.electrical.schedule[{k}] needs exactly max (rising, above 0) and input.")
                last = row["max"]
            if "bands" in a or "input" in a or "qty_per_size" in a:
                _vthrow(f"{w}: an electrical accessory rated by a schedule takes no bands / input / qty_per_size.")
            if "alias" in e:
                al = e["alias"]
                if not isinstance(al, dict) or set(al) != {"words", "line"} or not all(_nonempty_str(al[k]) for k in al) or "{item}" not in al["line"]:
                    _vthrow(f"{w}.electrical.alias needs exactly words and line (naming {{item}}).")
                _pattern(al["words"], f"{w}.electrical.alias.words")
            if "fill" in e and (not isinstance(e["fill"], dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in e["fill"].items())):
                _vthrow(f"{w}.electrical.fill must map attribute ids to string answers.")
        elif "electrical" in a:
            e = a["electrical"]
            if not isinstance(e, dict) or not (_ACCESSORY_ELECTRICAL_KEYS <= set(e) <= _ACCESSORY_ELECTRICAL_KEYS | {"alias", "fill"}) or not all(
                    _nonempty_str(e[k]) for k in _ACCESSORY_ELECTRICAL_KEYS):
                _vthrow(f"{w}.electrical needs {', '.join(sorted(_ACCESSORY_ELECTRICAL_KEYS))} (and optionally alias / fill).")
            if "{amp}" not in e["template"]:
                _vthrow(f"{w}.electrical.template must name {{amp}}.")
            if "alias" in e:
                al = e["alias"]
                if not isinstance(al, dict) or set(al) != {"words", "line"} or not all(_nonempty_str(al[k]) for k in al) or "{item}" not in al["line"]:
                    _vthrow(f"{w}.electrical.alias needs exactly words and line (naming {{item}}).")
                try:
                    re.compile(al["words"])
                except re.error as exc:
                    _vthrow(f"{w}.electrical.alias.words is not a valid pattern ({exc}).")
            if "fill" in e and (not isinstance(e["fill"], dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in e["fill"].items())):
                _vthrow(f"{w}.electrical.fill must map attribute ids to string answers.")
            if "bands" not in a:
                _vthrow(f"{w}: an electrical accessory takes its rating from a band table (bands).")
        if "electrical" not in a and sum(k in a for k in ("bands", "input", "qty_per_size")) != 1:
            _vthrow(f"{w} must carry exactly one of bands / input / qty_per_size.")
        if "qty_per_size" in a:
            qs = a["qty_per_size"]
            if not isinstance(qs, dict) or set(qs) != {"input", "line"} or not _nonempty_str(qs.get("input")):
                _vthrow(f"{w}.qty_per_size needs exactly input and line.")
            _sentence(qs, "line", f"{w}.qty_per_size", ("{size}", "{qty}"))
        if "follow_unit_brand" in a:
            fb = a["follow_unit_brand"]
            if not isinstance(fb, dict) or set(fb) != {"line"}:
                _vthrow(f"{w}.follow_unit_brand needs exactly line.")
            _sentence(fb, "line", f"{w}.follow_unit_brand", ("{brand}",))
        if "builtin" in a:
            bi = a["builtin"]
            if not isinstance(bi, dict) or set(bi) != {"words", "line"}:
                _vthrow(f"{w}.builtin needs exactly words and line.")
            _pattern(bi["words"], f"{w}.builtin.words")
            _sentence(bi, "line", f"{w}.builtin")
        if "note_words" in a:
            # VRF-7 (D1): words that ask the reviewer to check the line (kept)
            nw = a["note_words"]
            if not isinstance(nw, dict) or set(nw) != {"words", "line"}:
                _vthrow(f"{w}.note_words needs exactly words and line.")
            _pattern(nw["words"], f"{w}.note_words.words")
            _sentence(nw, "line", f"{w}.note_words", ("{said}",))
        if "input" in a and not _nonempty_str(a["input"]):
            _vthrow(f"{w}.input must name a Pricing Input.")
        if "bands" in a:
            b = a["bands"]
            if not isinstance(b, dict) or not b or set(b) - set(a["roles"]):
                _vthrow(f"{w}.bands must hold a band table per role it names.")
            for side, bands in b.items():
                _validate_bands(bands, f"{w}.bands.{side}")
        if "choice" in a:
            ch = a["choice"]
            if not isinstance(ch, dict) or not ({"attr", "default", "words"} <= set(ch) <= {"attr", "default", "words"} | _CHOICE_OPTIONAL_KEYS) \
                    or not _nonempty_str(ch["attr"]) or not _nonempty_str(ch["default"]) or not isinstance(ch["words"], dict) or not ch["words"]:
                _vthrow(f"{w}.choice needs attr, default and words (and optionally {', '.join(sorted(_CHOICE_OPTIONAL_KEYS))}).")
            for v, pat in ch["words"].items():
                try:
                    re.compile(pat)
                except re.error as exc:
                    _vthrow(f"{w}.choice.words['{v}'] is not a valid pattern ({exc}).")
            # VRF-6 (F1): the words that decide first, the model's own answer, the notes read with the row
            fw = ch.get("first_words", {})
            if not isinstance(fw, dict) or any(not _nonempty_str(v) for v in fw):
                _vthrow(f"{w}.choice.first_words must map values to patterns.")
            for v, pat in fw.items():
                _pattern(pat, f"{w}.choice.first_words['{v}']")
            if "model_attr" in ch and not _nonempty_str(ch["model_attr"]):
                _vthrow(f"{w}.choice.model_attr must name a question.")
            if "read_notes" in ch and not isinstance(ch["read_notes"], bool):
                _vthrow(f"{w}.choice.read_notes must be true or false.")
            if "conflict" in ch:
                # VRF-7 (D2): a type the BoQ's words decided, kept where another note names another type -- noted
                cf = ch["conflict"]
                if not isinstance(cf, dict) or not ({"line"} <= set(cf) <= {"line", "both_line", "pairs", "head"}):
                    _vthrow(f"{w}.choice.conflict needs exactly line.")
                _sentence(cf, "line", f"{w}.choice.conflict", ("{first}", "{said}", "{value}"))
                # VRF-8 (W7 / K1c): the both-types note, more both-type spellings, the head a sibling unit type is read in
                if "both_line" in cf:
                    _sentence(cf, "both_line", f"{w}.choice.conflict", ("{first}", "{said}", "{value}"))
                if "pairs" in cf:
                    _pattern(cf["pairs"], f"{w}.choice.conflict.pairs")
                if "head" in cf and (not isinstance(cf["head"], int) or isinstance(cf["head"], bool) or cf["head"] <= 0):
                    _vthrow(f"{w}.choice.conflict.head must be a positive whole number.")
    return ids


def _validate_safeguard(sg, include_ids, loc):
    """VRF-5 (owner R1 SAFEGUARD, ANSWER 9) -- `extras.safeguard`: the three question suffixes, the WHERE value meaning the row's
    own text, the own-row rule per include id (words / not_words compile; families), the lines and their placeholders."""
    if not isinstance(sg, dict) or not (_SAFEGUARD_KEYS <= set(sg) <= _SAFEGUARD_KEYS | _SAFEGUARD_OPTIONAL_KEYS):
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_SAFEGUARD_KEYS))} (and optionally {', '.join(sorted(_SAFEGUARD_OPTIONAL_KEYS))}).")
    # VRF-6 (F4, owner Q-pre 10 / 11, Q7)
    if "match" in sg and sg["match"] != "category":
        _vthrow(f"{loc}.match must be 'category'.")
    # VRF-7 (B7 / B8): the own-row check for every extra; the per-include words question and the quoting lines
    if "own_row_always" in sg and sg["own_row_always"] is not True:
        _vthrow(f"{loc}.own_row_always must be true (leave it out for VRF-6's rule).")
    if "words_suffix" in sg:
        if not _nonempty_str(sg["words_suffix"]):
            _vthrow(f"{loc}.words_suffix must be a non-empty string.")
        for k, phs in (("added_q", ("{label}", "{words}", "{where}")), ("excluded_q", ("{label}", "{words}", "{where}", "{rows}")),
                       ("not_added_q", ("{label}", "{words}", "{where}", "{why}"))):
            _sentence(sg.get("lines"), k, f"{loc}.lines", phs)
    if "control_wiring" in sg:
        cw = sg["control_wiring"]
        if not isinstance(cw, dict) or set(cw) != {"words", "line"}:
            _vthrow(f"{loc}.control_wiring needs exactly words and line.")
        _pattern(cw["words"], f"{loc}.control_wiring.words")
        _sentence(cw, "line", f"{loc}.control_wiring")
    if "note_wins" in sg:
        nw = sg["note_wins"]
        if not isinstance(nw, dict) or not ({"words", "ids", "line"} <= set(nw) <= {"words", "ids", "line", "line_silent"}) \
                or not isinstance(nw["ids"], list) or not nw["ids"] or set(nw["ids"]) - set(include_ids):
            _vthrow(f"{loc}.note_wins needs exactly words, ids (includes the config declares) and line.")
        _pattern(nw["words"], f"{loc}.note_wins.words")
        _sentence(nw, "line", f"{loc}.note_wins", ("{label}", "{said}"))
        # VRF-8 (W5): the note said also where the model read no such include
        if "line_silent" in nw:
            _sentence(nw, "line_silent", f"{loc}.note_wins", ("{label}", "{said}"))
    # VRF-8 (D14-7): only verified quotes are shown
    if "verified_quotes" in sg and sg["verified_quotes"] is not True:
        _vthrow(f"{loc}.verified_quotes must be true (leave it out otherwise).")
    # VRF-9 (S5): the panel's own notes quote exact stretches and name each quote's row
    if "exact_quotes" in sg and sg["exact_quotes"] is not True:
        _vthrow(f"{loc}.exact_quotes must be true (leave it out otherwise).")
    for k in ("where_suffix", "wording_suffix", "qty_suffix", "row_value"):
        if not _nonempty_str(sg[k]):
            _vthrow(f"{loc}.{k} must be a non-empty string.")
    own = sg["own_row"]
    if not isinstance(own, dict) or set(own) - set(include_ids):
        _vthrow(f"{loc}.own_row names includes the config does not declare ({', '.join(sorted(set(own or {}) - set(include_ids)))}).")
    for iid, rule in own.items():
        if not isinstance(rule, dict) or "words" not in rule or set(rule) - {"words", "not_words", "families"} - _OWN_ROW_OPTIONAL_KEYS:
            _vthrow(f"{loc}.own_row['{iid}'] needs words (and optionally not_words / families / {' / '.join(sorted(_OWN_ROW_OPTIONAL_KEYS))}).")
        cats = rule.get("categories", [])
        if not isinstance(cats, list) or not all(_nonempty_str(c) for c in cats):
            _vthrow(f"{loc}.own_row['{iid}'].categories must list category ids.")
        for k in ("category_words", "category_not_families"):
            m = rule.get(k, {})
            if not isinstance(m, dict) or set(m) - set(cats) or not all(isinstance(v, list) and all(_nonempty_str(x) for x in v) for v in m.values()):
                _vthrow(f"{loc}.own_row['{iid}'].{k} must map categories it names to lists.")
        for pats in (rule.get("category_words") or {}).values():
            for pat in pats:
                _pattern(pat, f"{loc}.own_row['{iid}'].category_words")
        for k in ("words", "not_words"):
            for pat in rule.get(k) or []:
                try:
                    re.compile(pat)
                except re.error as exc:
                    _vthrow(f"{loc}.own_row['{iid}'].{k}: '{pat}' is not a valid pattern ({exc}).")
    lines = sg["lines"]
    if not isinstance(lines, dict) or not set(_SAFEGUARD_LINES) <= set(lines) or not all(_nonempty_str(v) for v in lines.values()):
        _vthrow(f"{loc}.lines needs {', '.join(sorted(_SAFEGUARD_LINES))} (non-empty).")
    for k, phs in _SAFEGUARD_LINES.items():
        for ph in phs:
            if ph not in lines[k]:
                _vthrow(f"{loc}.lines.{k} must name {ph}.")


def _validate_sheet_heading_notes(notes, loc):
    """VP-1 (N5, owner VR1 2026-11-12 23:59 / 11-13 00:09 / 00:33): a non-empty list; each entry a heading pattern, the category
    whose rows on the sheet it names, the line naming them ({rows}), the line where the sheet has none, an optional cap of row
    numbers named (then "and N more"), and the ruling. Display only."""
    if not isinstance(notes, list) or not notes:
        _vthrow(f"{loc} must be a non-empty list.")
    for i, n in enumerate(notes):
        w = f"{loc}[{i}]"
        if not isinstance(n, dict) or not ({"pattern", "category", "with_rows", "none", "rule"} <= set(n)
                                           <= {"pattern", "category", "with_rows", "none", "cap", "rule", "rules_page_line"}):
            _vthrow(f"{w} needs exactly pattern, category, with_rows, none and rule (and optionally cap, rules_page_line).")
        if "rules_page_line" in n:   # CAT-1: the ruled rules-page sentence, shown as written
            _sentence(n, "rules_page_line", w)
        _pattern(n["pattern"], f"{w}.pattern")
        if not _nonempty_str(n["category"]):
            _vthrow(f"{w}.category must be a category id.")
        _sentence(n, "with_rows", w, ("{rows}",))
        _sentence(n, "none", w)
        if not _nonempty_str(n["rule"]):
            _vthrow(f"{w}.rule must be a non-empty string.")
        if "cap" in n and (not isinstance(n["cap"], int) or isinstance(n["cap"], bool) or n["cap"] < 1):
            _vthrow(f"{w}.cap must be a positive whole number.")


def _validate_scope_rule(r, w):
    """VAV-2c2 (R1 / R2) -- `scope.rule`: the words it reads (each a pattern), the box families, the installation item, the threshold
    input, the optional point-4 answer, and a note for every case with its placeholders."""
    if not isinstance(r, dict) or not (_SCOPE_RULE_KEYS <= set(r) <= _SCOPE_RULE_KEYS | _SCOPE_RULE_OPTIONAL):
        _vthrow(f"{w} needs exactly {', '.join(sorted(_SCOPE_RULE_KEYS))} (and optionally {', '.join(sorted(_SCOPE_RULE_OPTIONAL))}).")
    for k in ("item_words", "install_start", "supply_start", "supply_of", "existing_words", "by_others", "install_only_words", "supply_only_words"):
        _pattern(r[k], f"{w}.{k}")
    if not isinstance(r["box_families"], list) or not r["box_families"] or not all(_nonempty_str(x) for x in r["box_families"]):
        _vthrow(f"{w}.box_families must be a non-empty list of family names.")
    for k in ("install_family", "threshold_input"):
        if not _nonempty_str(r[k]):
            _vthrow(f"{w}.{k} must be a non-empty string.")
    if "needs_installing" in r:
        ni = r["needs_installing"]
        if not isinstance(ni, dict) or set(ni) != {"attr", "no", "reason_attr"} or not all(_nonempty_str(ni[k]) for k in ni):
            _vthrow(f"{w}.needs_installing needs exactly attr, no and reason_attr (non-empty strings).")
    n = r["notes"]
    if not isinstance(n, dict) or set(n) != set(_SCOPE_RULE_NOTES) | {"F_said"}:
        _vthrow(f"{w}.notes needs exactly {', '.join(sorted(set(_SCOPE_RULE_NOTES) | {'F_said'}))}.")
    for k, ph in _SCOPE_RULE_NOTES.items():
        _sentence(n, k, f"{w}.notes", ph)
    fs = n["F_said"]
    if not isinstance(fs, dict) or set(fs) != _SCOPE_RULE_SAID or not all(_nonempty_str(v) for v in fs.values()):
        _vthrow(f"{w}.notes.F_said needs exactly {', '.join(sorted(_SCOPE_RULE_SAID))} (non-empty strings).")
    if "install_heading_not" in r:
        _pattern(r["install_heading_not"], f"{w}.install_heading_not")
    if "install_row_texts" in r:
        it = r["install_row_texts"]
        if not isinstance(it, dict) or not it or not set(it) <= set(_INSTALL_ROW_TEXTS):
            _vthrow(f"{w}.install_row_texts needs one or more of {', '.join(sorted(_INSTALL_ROW_TEXTS))}.")
        for k in it:
            _sentence(it, k, f"{w}.install_row_texts", _INSTALL_ROW_TEXTS[k])


def _validate_chain_values(cv, spec, by_id, loc):
    """VAV-2c3 FIX-2 (owner 2026-11-24 19:53 A1 / A2, 20:00 B2-1) -- `pricing.chain_values`: each rule an id (unique), the attribute it sets
    (a question of list_spec, or, with `section`, of that delegated section), the words (a pattern) and optional `unless` words, the model
    answers it replaces (`when`: strings or null), the value and the line (a sentence; {said} / {where} optional); `families` (names of this
    config's families) or `section` (a delegated section id) -- exactly one; optional `from_attr` (a text attribute read instead of the
    row's chain) and `not_if_row_has` ({attr, value})."""
    if not isinstance(cv, list) or not cv:
        _vthrow(f"{loc} must be a non-empty list.")
    fams = set(((spec.get("pricing") or {}).get("families") or {}).keys())
    secs = {x.get("id") for x in spec.get("sections") or [] if isinstance(x, dict)}
    ids = set()
    for r in cv:
        if not isinstance(r, dict) or not _CHAIN_VALUE_KEYS <= set(r) or set(r) - _CHAIN_VALUE_KEYS - _CHAIN_VALUE_OPTIONAL:
            _vthrow(f"{loc} entries need {', '.join(sorted(_CHAIN_VALUE_KEYS))} ({', '.join(sorted(_CHAIN_VALUE_OPTIONAL))} optional).")
        w = f"{loc}[{r.get('id')!r}]"
        if not _nonempty_str(r["id"]) or r["id"] in ids:
            _vthrow(f"{w}.id must be a new, unique name.")
        ids.add(r["id"])
        if ("families" in r) == ("section" in r):
            _vthrow(f"{w} must carry exactly one of families / section.")
        if "families" in r and (not isinstance(r["families"], list) or not r["families"] or not set(r["families"]) <= fams):
            _vthrow(f"{w}.families must name families of this config.")
        if "section" in r and r["section"] not in secs:
            _vthrow(f"{w}.section must name a delegated section of this config.")
        if not _nonempty_str(r["attr"]) or not _nonempty_str(r["value"]) or not _nonempty_str(r["line"]):
            _vthrow(f"{w}: attr, value and line must be non-empty strings.")
        if "families" in r and r["attr"] not in by_id:
            _vthrow(f"{w}.attr must name a question of list_spec.attribute_definitions.")
        _pattern(r["words"], f"{w}.words")
        if "unless" in r:
            _pattern(r["unless"], f"{w}.unless")
        if not isinstance(r["when"], list) or not r["when"] or not all(x is None or _nonempty_str(x) for x in r["when"]):
            _vthrow(f"{w}.when must be a non-empty list of answers (strings, or null for not answered).")
        if "from_attr" in r and not _nonempty_str(r["from_attr"]):
            _vthrow(f"{w}.from_attr must be a non-empty string.")
        nr = r.get("not_if_row_has")
        if nr is not None and (not isinstance(nr, dict) or set(nr) != {"attr", "value"} or not all(_nonempty_str(nr[k]) for k in nr)):
            _vthrow(f"{w}.not_if_row_has needs exactly attr and value (non-empty strings).")


def _validate_scope(sc, loc):
    """VRF-5 (owner R4-R8) -- `extras.scope`: the choice values (the first = supply + installation), the two that change the
    row, the uplift input, the calculator's title and the lines."""
    if not isinstance(sc, dict) or not (_SCOPE_KEYS <= set(sc) <= _SCOPE_KEYS | _SCOPE_OPTIONAL_KEYS):
        _vthrow(f"{loc} needs exactly {', '.join(sorted(_SCOPE_KEYS))} (and optionally {', '.join(sorted(_SCOPE_OPTIONAL_KEYS))}).")
    # VRF-6 (owner Q5; INSTALLATION-ONLY 11:50 / 11:55)
    if "conflict" in sc:
        cf = sc["conflict"]
        if not isinstance(cf, dict) or set(cf) != {"words", "with_row", "no_row"}:
            _vthrow(f"{loc}.conflict needs exactly words, with_row and no_row.")
        _pattern(cf["words"], f"{loc}.conflict.words")
        _sentence(cf, "with_row", f"{loc}.conflict", ("{said}", "{rows}"))
        _sentence(cf, "no_row", f"{loc}.conflict", ("{said}",))
    if "install_only_normal" in sc and (sc["install_only_normal"] not in list(sc.get("options") or [])[1:]
                                        or sc["install_only_normal"] in (sc.get("supply_only"), sc.get("install_only"))):
        _vthrow(f"{loc}.install_only_normal must be an option of its own after the first.")
    if "install_only_normal" in sc and "supply_row" not in sc:
        _vthrow(f"{loc}.install_only_normal needs supply_row (its note).")
    # VRF-8 (D1): a supply + installation row under a "Supply of" heading with an installation note -- noted
    if "supply_heading" in sc:
        sh = sc["supply_heading"]
        if not isinstance(sh, dict) or set(sh) != {"heading_words", "install_words", "note"}:
            _vthrow(f"{loc}.supply_heading needs exactly heading_words, install_words and note.")
        _pattern(sh["heading_words"], f"{loc}.supply_heading.heading_words")
        _pattern(sh["install_words"], f"{loc}.supply_heading.install_words")
        _sentence(sh, "note", f"{loc}.supply_heading", ("{heading}", "{said}"))
    # VRF-9 (S3 / S4 / S9): the scope note always; installation at any level; gas charging always both
    if "always_note" in sc:
        an, w = sc["always_note"], f"{loc}.always_note"
        if not isinstance(an, dict) or not ({"row_words", "install_words", "note"} <= set(an) <= {"row_words", "install_words", "not_words", "note"}):
            _vthrow(f"{w} needs exactly row_words, install_words and note (and optionally not_words).")
        for k in ("row_words", "install_words") + (("not_words",) if "not_words" in an else ()):
            _pattern(an[k], f"{w}.{k}")
        _sentence(an, "note", w, ("{row}", "{said}", "{where}"))
    if "any_level" in sc:
        al, w = sc["any_level"], f"{loc}.any_level"
        if not isinstance(al, dict) or not ({"install_words", "note"} <= set(al) <= {"install_words", "not_words", "keep_words", "note"}):
            _vthrow(f"{w} needs exactly install_words and note (and optionally not_words, keep_words).")
        for k in ("install_words",) + tuple(k for k in ("not_words", "keep_words") if k in al):
            _pattern(al[k], f"{w}.{k}")
        _sentence(al, "note", w, ("{said}", "{where}"))
    # VRF-9 (S11, ANSWER 11): the scope pick on a BoQ row's helper panel -- the note when the user changed the helper's scope
    if "panel_pick" in sc:
        pk, w = sc["panel_pick"], f"{loc}.panel_pick"
        if not isinstance(pk, dict) or set(pk) != {"note"}:
            _vthrow(f"{w} needs exactly note.")
        _sentence(pk, "note", w, ("{helper}",))
    # VAV-2c1 (R5, owner 2026-11-22 10:58 / 11:02): the lines of the row follow its scope
    if "lines_follow" in sc:
        lf, w = sc["lines_follow"], f"{loc}.lines_follow"
        if not isinstance(lf, dict) or set(lf) != {"word"}:
            _vthrow(f"{w} needs exactly word.")
        _sentence(lf, "word", w)
    if "always_both" in sc:
        ab, w = sc["always_both"], f"{loc}.always_both"
        if not isinstance(ab, dict) or set(ab) != {"families", "note"} or not isinstance(ab["families"], list) or not ab["families"] \
                or not all(_nonempty_str(f) for f in ab["families"]):
            _vthrow(f"{w} needs exactly families (a non-empty list) and note.")
        _sentence(ab, "note", w)
    # VAV-2c2 (R3 a): the notes of a scope the user or the Calculator chose -- each key one of `lines` (or the supply row's normal_note)
    if "chosen_lines" in sc:
        cl, w = sc["chosen_lines"], f"{loc}.chosen_lines"
        allowed = set(sc.get("lines") or {}) | ({"normal_note"} if "supply_row" in sc else set())
        if not isinstance(cl, dict) or not cl or not set(cl) <= allowed:
            _vthrow(f"{w} needs one or more of the scope's lines ({', '.join(sorted(allowed))}).")
        for k in cl:
            _sentence(cl, k, w)
    # VAV-2c3 (R5 F3): the Calculator's Supply only by its Scope box line alone
    if "calculator_scope_box_only" in sc and sc["calculator_scope_box_only"] is not True:
        _vthrow(f"{loc}.calculator_scope_box_only must be true (or absent).")
    # VAV-2c2 (R1 / R2): the scope rule
    if "rule" in sc:
        _validate_scope_rule(sc["rule"], f"{loc}.rule")
    if "supply_row" in sc:
        sr = sc["supply_row"]
        # DU-1 (G-4): an optional `uplift: true` -- the supply-on-its-own-row case charges install x (1 + the uplift input)
        # DU-3 (R3, QR-1 Q7 (a)): an optional `pair_note` -- the reverse pair rule's supply-only sentence naming the installation row(s)
        if not isinstance(sr, dict) or not ({"normal_note", "with_row", "no_row"} <= set(sr) <= {"normal_note", "with_row", "no_row", "uplift", "pair_note"}) \
                or ("uplift" in sr and sr["uplift"] is not True):
            _vthrow(f"{loc}.supply_row needs exactly normal_note, with_row and no_row (and optionally uplift: true, pair_note).")
        if "pair_note" in sr:
            _sentence(sr, "pair_note", f"{loc}.supply_row", ("{rows}",))
        _sentence(sr, "normal_note", f"{loc}.supply_row")
        _sentence(sr, "with_row", f"{loc}.supply_row", ("{rows}",))
        _sentence(sr, "no_row", f"{loc}.supply_row")
    opts = sc["options"]
    if not isinstance(opts, list) or len(opts) < 3 or not all(_nonempty_str(o) for o in opts) or len(set(opts)) != len(opts):
        _vthrow(f"{loc}.options must list at least three distinct values.")
    if sc["supply_only"] not in opts[1:] or sc["install_only"] not in opts[1:] or sc["supply_only"] == sc["install_only"]:
        _vthrow(f"{loc}.supply_only / install_only must be two different options after the first.")
    for k in ("uplift_input", "title"):
        if not _nonempty_str(sc[k]):
            _vthrow(f"{loc}.{k} must be a non-empty string.")
    lines = sc["lines"]
    if not isinstance(lines, dict) or not set(_SCOPE_LINES) <= set(lines) or not all(_nonempty_str(v) for v in lines.values()):
        _vthrow(f"{loc}.lines needs {', '.join(sorted(_SCOPE_LINES))} (non-empty).")
    for k, phs in _SCOPE_LINES.items():
        for ph in phs:
            if ph not in lines[k]:
                _vthrow(f"{loc}.lines.{k} must name {ph}.")


EXTRAS_PIPE_CELLS = ("supply_mm", "return_mm", "insulation_mm")
EXTRAS_CABLE_CELLS = ("cores", "sqmm")


def extras_input_ids(cfg):
    """VRF-3b: every Pricing Input id a config's `extras` reads -- one per table cell (`<band input>_<cell>`) plus the two
    lengths. PURE; [] for a config without `extras`. The used-by walk (`csv_exporter.pricing_input_used_by`) and the
    cross-category check read this one list."""
    pr = ((cfg or {}).get("list_spec") or {}).get("pricing") if isinstance(cfg, dict) else None
    ex = (pr or {}).get("extras") if isinstance(pr, dict) else None
    if not isinstance(ex, dict):
        # VP-1 (N1): a pricing-level scope (a category without extras) reads its own installation-only uplift
        sc = (pr or {}).get("scope") if isinstance(pr, dict) else None
        out = [sc["uplift_input"]] if isinstance(sc, dict) and isinstance(sc.get("uplift_input"), str) and sc["uplift_input"] else []
        # DU-3 (R1, owner 2026-11-16 16:38): the duct-insulation coverage threshold is a Pricing Input (the twin of scopeUses)
        si = (pr or {}).get("sheet_insulation") if isinstance(pr, dict) else None
        if isinstance(si, dict) and isinstance(si.get("threshold_input"), str) and si["threshold_input"]:
            out.append(si["threshold_input"])
        # VAV-2a: the VAV keys' inputs (a block without them adds nothing)
        out += vav_sheet_input_ids(pr)
        return out
    out = []
    for side in ("indoor", "outdoor"):
        out += [f"{b.get('input')}_{k}" for b in ((ex.get("pipe_bands") or {}).get(side) or []) if isinstance(b, dict) for k in EXTRAS_PIPE_CELLS]
        out += [f"{b.get('input')}_{k}" for b in ((ex.get("power_bands") or {}).get(side) or []) if isinstance(b, dict) for k in EXTRAS_CABLE_CELLS]
    out += [f"{ex.get('comm_input')}_{k}" for k in EXTRAS_CABLE_CELLS]
    out += [ex.get("copper_length_input"), ex.get("cable_length_input")]
    out += accessory_input_ids(ex)
    return [i for i in out if isinstance(i, str) and i]


def accessory_input_ids(ex):
    """VRF-5 (owner ANSWER 4-6): the Pricing Inputs the accessories and the scope read -- each band's `<input>_qty` (or, for an
    electrical accessory, `<input>_<rating_key>`), each flat input, and the installation-only uplift. PURE."""
    out = []
    for a in (ex.get("accessories") or []) if isinstance(ex, dict) else []:
        if not isinstance(a, dict):
            continue
        key = (a.get("electrical") or {}).get("rating_key") if isinstance(a.get("electrical"), dict) else None
        for bands in ((a.get("bands") or {}).values() if isinstance(a.get("bands"), dict) else []):
            out += [f"{b.get('input')}_{key or 'qty'}" for b in (bands or []) if isinstance(b, dict)]
        if a.get("input"):
            out.append(a["input"])
        # VRF-6: gas kg = HP x its input; the MCB / ELCB rating schedule's inputs
        if isinstance(a.get("qty_per_size"), dict) and a["qty_per_size"].get("input"):
            out.append(a["qty_per_size"]["input"])
        sch = (a.get("electrical") or {}).get("schedule") if isinstance(a.get("electrical"), dict) else None
        out += [r.get("input") for r in (sch or []) if isinstance(r, dict)]
    sc = ex.get("scope") if isinstance(ex, dict) else None
    if isinstance(sc, dict) and sc.get("uplift_input"):
        out.append(sc["uplift_input"])
    return [i for i in out if isinstance(i, str) and i]


def scope_problems(configs, items):
    """VP-1 (N1) -- the CROSS-ITEM half of a pricing-level `scope`, PURE: its uplift input must be an item of a `*_pricing_input`
    kind of the config's discipline (the `extras_problems` rule for VRF's)."""
    from nirmaan_stack.services.boq_rate_master.csv_exporter import is_pricing_input_kind
    inputs = {str((it.get("attributes") or {}).get("item") or "") for it in items or []
              if isinstance(it, dict) and is_pricing_input_kind(it.get("kind"))}
    out = []
    for c in configs or []:
        pr = ((c.get("list_spec") if isinstance(c, dict) else None) or {}).get("pricing")
        sc = pr.get("scope") if isinstance(pr, dict) else None
        if isinstance(sc, dict) and sc.get("uplift_input") not in inputs:
            out.append(f"'{c.get('category_id')}' scope: the uplift input '{sc.get('uplift_input')}' is not a Pricing Input item.")
        # DU-3 (R1): the sheet_insulation threshold must be a Pricing Input item of the discipline too
        si = pr.get("sheet_insulation") if isinstance(pr, dict) else None
        if isinstance(si, dict) and "threshold_input" in si and si.get("threshold_input") not in inputs:
            out.append(f"'{c.get('category_id')}' sheet_insulation: the threshold input '{si.get('threshold_input')}' is not a Pricing Input item.")
        # VAV-2a: each input a VAV-2a key reads must be a Pricing Input item of the discipline too
        for iid in vav_sheet_input_ids(pr):
            if iid not in inputs:
                out.append(f"'{c.get('category_id')}' VAV-2a: the input '{iid}' is not a Pricing Input item.")
        # VAV-2b1: each shared item's SKU must be exactly one item (its rates are read live)
        ss = pr.get("sheet_shares") if isinstance(pr, dict) else None
        for sh in ((ss or {}).get("shares") or []) if isinstance(ss, dict) else []:
            for pt in (sh.get("parts") or []) if isinstance(sh, dict) else []:
                sku = pt.get("sku") if isinstance(pt, dict) else None
                if not isinstance(sku, dict):
                    continue
                if sku.get("item_uid"):   # CAT-1: by item_uid (the name read live from `attr`)
                    hits = [it for it in items or [] if isinstance(it, dict) and (it.get("item_uid") or "").strip() == sku["item_uid"]]
                    n = len(hits)
                    if n == 1 and (hits[0].get("attributes") or {}).get(sku.get("attr")) in (None, ""):
                        out.append(f"'{c.get('category_id')}' sheet_shares: the SKU {sku['item_uid']} carries no '{sku.get('attr')}' name.")
                    shown = sku["item_uid"]
                else:
                    n = sum(1 for it in items or [] if isinstance(it, dict) and it.get("kind") == sku.get("kind")
                            and (it.get("attributes") or {}).get(sku.get("attr")) == sku.get("value"))
                    shown = sku.get("value")
                if n != 1:
                    out.append(f"'{c.get('category_id')}' sheet_shares: the SKU '{shown}' matches {n} items (one needed).")
    return out


def extras_problems(configs, items, only=None):
    """VRF-3b -- the CROSS-CATEGORY half of `extras`, PURE (the `delegated_section_problems` shape): `configs` every config
    the check may resolve against, `items` every item it may count. The copper and insulation targets must be item-list
    configs of THIS discipline with pricing rules, never the owner, each offering and stocking its named family; every
    Pricing Input the extras name must be an item of a `*_pricing_input` kind here. The cable target is ANOTHER
    discipline's, read only: named, never resolved or written here (owner SHEETS: "cable = Electrical")."""
    from nirmaan_stack.services.boq_rate_master.csv_exporter import is_pricing_input_kind
    by_cat = {}
    for c in configs or []:
        if isinstance(c, dict) and _nonblank(c.get("category_id")):
            by_cat[(str(c.get("discipline") or "").strip(), c["category_id"].strip())] = c
    inputs = {str((it.get("attributes") or {}).get("item") or "") for it in items or []
              if isinstance(it, dict) and is_pricing_input_kind(it.get("kind"))}
    out = []
    for c in configs or []:
        ex = (((c.get("list_spec") if isinstance(c, dict) else None) or {}).get("pricing") or {}).get("extras")
        if not isinstance(ex, dict):
            continue
        # `only`: the categories being WRITTEN -- another live config's extras are not re-checked against a payload that replaces
        # its inputs (the used-by guard refuses deleting / renaming an input in use; found by test_piping_v34 23's corpus check)
        if only is not None and str(c.get("category_id") or "").strip() not in only:
            continue
        disc, own = str(c.get("discipline") or "").strip(), str(c.get("category_id") or "").strip()
        where = f"'{own}' extras"
        for k in ("copper", "insulation"):
            t = ex.get(k) or {}
            cat = str(t.get("category") or "").strip()
            tc = by_cat.get((disc, cat))
            tpr = ((tc or {}).get("list_spec") or {}).get("pricing") if isinstance(tc, dict) else None
            if cat == own:
                out.append(f"{where}: {k} names its own category.")
                continue
            if not isinstance(tc, dict) or not isinstance(tpr, dict):
                out.append(f"{where}: {k} names category '{cat}', which is not an item-list category of {disc}.")
                continue
            fam_attr = (tc.get("list_spec") or {}).get("family_attribute_id") or "family"
            fam = t.get("family")
            if fam not in (tpr.get("families") or {}):
                out.append(f"{where}: {k} names family '{fam}', which '{cat}' does not price.")
                continue
            if not any(isinstance(it, dict) and it.get("kind") in _pricing_kinds(tpr)
                       and (it.get("attributes") or {}).get(fam_attr) == fam for it in items or []):
                out.append(f"{where}: {k} names family '{fam}', which has no active SKU in '{cat}'.")
        if ex.get("insulation", {}).get("category") == ex.get("copper", {}).get("category"):
            out.append(f"{where}: copper and insulation name the same category.")
        cable = ex.get("cable") or {}
        if str(cable.get("discipline") or "").strip() in ("", disc):
            out.append(f"{where}: the cable is ANOTHER discipline's category, read only - its discipline must be named and differ from {disc}.")
        # ONE single-factor input per table cell: a band's input id is the PREFIX of its cells
        named = [f"{b.get('input')}_{k}" for side in ("indoor", "outdoor") for b in ((ex.get("pipe_bands") or {}).get(side) or [])
                 if isinstance(b, dict) for k in EXTRAS_PIPE_CELLS]
        named += [f"{b.get('input')}_{k}" for side in ("indoor", "outdoor") for b in ((ex.get("power_bands") or {}).get(side) or [])
                  if isinstance(b, dict) for k in EXTRAS_CABLE_CELLS]
        named += [f"{ex.get('comm_input')}_{k}" for k in EXTRAS_CABLE_CELLS]
        named += [ex.get("copper_length_input"), ex.get("cable_length_input")]
        named += accessory_input_ids(ex)
        # VRF-5: an accessory priced by this category's own rules names a family it prices AND stocks; an electrical one is
        # another discipline's, read only (named, never resolved here)
        own_pr = ((c.get("list_spec") or {}).get("pricing") or {})
        own_fam_attr = (c.get("list_spec") or {}).get("family_attribute_id") or "family"
        for a in ex.get("accessories") or []:
            if not isinstance(a, dict):
                continue
            if a.get("family") and not any(isinstance(it, dict) and it.get("kind") in _pricing_kinds(own_pr)
                                           and (it.get("attributes") or {}).get(own_fam_attr) == a["family"] for it in items or []):
                out.append(f"{where}: accessory '{a.get('id')}' names family '{a['family']}', which has no active SKU here.")
            el = a.get("electrical")
            if isinstance(el, dict) and str(el.get("discipline") or "").strip() in ("", disc):
                out.append(f"{where}: accessory '{a.get('id')}' is ANOTHER discipline's item, read only - its discipline must be named and differ from {disc}.")
        for iid in named:
            if iid not in inputs:
                out.append(f"{where}: Pricing Input '{iid}' is not an item of this discipline.")
    return out


def _nonempty_str(v):
    return isinstance(v, str) and bool(v.strip())


def _validate_extras_from_model(fm, loc):
    """VRF-4 (owner "q1 ok") -- `extras.from_model`: each include maps to the per-item Yes / No question that reads it, `yes`
    is the value meaning included, the copied-words ids are question ids, `comm_words` compiles. That each id is a declared
    question with the right type is checked against the definitions by `_validate_vrf4_reads` (the definitions sit beside
    `pricing`)."""
    if not isinstance(fm, dict) or not ({"includes", "yes"} <= set(fm) <= _EXTRAS_FROM_MODEL_KEYS):
        _vthrow(f"{loc} needs includes and yes (and optionally {', '.join(sorted(_EXTRAS_FROM_MODEL_KEYS - {'includes', 'yes'}))}).")
    inc = fm["includes"]
    if not isinstance(inc, dict) or not inc or set(inc) - set(_EXTRAS_INCLUDE_IDS) or not all(_nonempty_str(v) for v in inc.values()):
        _vthrow(f"{loc}.includes must map include ids ({', '.join(_EXTRAS_INCLUDE_IDS)}) to question ids.")
    if not _nonempty_str(fm["yes"]):
        _vthrow(f"{loc}.yes must be the value that means included.")
    for k in ("copper_size", "insulation_thickness", "cable_spec", "length", "comm_words", "scope"):
        if k in fm and not _nonempty_str(fm[k]):
            _vthrow(f"{loc}.{k} must be a non-empty string.")
    # VRF-7 (A2 / A3): the armoured question per cable; the length question per cable / pipe item
    for k, allowed in (("armoured", {"power", "comm"}), ("length_by_item", {"power", "comm", "copper"})):
        if k in fm and (not isinstance(fm[k], dict) or not fm[k] or set(fm[k]) - allowed or not all(_nonempty_str(v) for v in fm[k].values())):
            _vthrow(f"{loc}.{k} must map {' / '.join(sorted(allowed))} to question ids.")
    if "accessory_includes" in fm and (not isinstance(fm["accessory_includes"], dict) or not fm["accessory_includes"]
                                       or not all(_nonempty_str(v) for v in fm["accessory_includes"].values())):
        _vthrow(f"{loc}.accessory_includes must map accessory ids to question ids.")
    if "comm_words" in fm:
        try:
            re.compile(fm["comm_words"])
        except re.error as exc:
            _vthrow(f"{loc}.comm_words is not a valid pattern ({exc}).")


def _validate_working_standby(ws, loc):
    """VRF-4 (R-WS, D-5 "option D", D-9) -- `working_standby`: the copied-words question, the patterns (each compiles) and
    the bar (a title and a line naming {said} and {qty}). The question is checked against the definitions by
    `_validate_vrf4_reads`."""
    if not isinstance(ws, dict) or set(ws) != _WORKING_STANDBY_KEYS:
        _vthrow(f"{loc} needs exactly attr, words and bar.")
    if not _nonempty_str(ws["attr"]):
        _vthrow(f"{loc}.attr must name the question that copies the working + standby words.")
    if not isinstance(ws["words"], list) or not ws["words"] or not all(_nonempty_str(w) for w in ws["words"]):
        _vthrow(f"{loc}.words must be a non-empty list of patterns.")
    for w in ws["words"]:
        try:
            re.compile(w)
        except re.error as exc:
            _vthrow(f"{loc}.words: '{w}' is not a valid pattern ({exc}).")
    bar = ws["bar"]
    if not isinstance(bar, dict) or set(bar) != {"title", "line"} or not all(_nonempty_str(bar[k]) for k in bar):
        _vthrow(f"{loc}.bar needs exactly a title and a line.")
    for ph in ("{said}", "{qty}"):
        if ph not in bar["line"]:
            _vthrow(f"{loc}.bar.line must name {ph}.")


def _validate_vrf4_reads(cfg, pr, by_id):
    """VRF-4 -- every answer the pricer reads off a MODEL ITEM must be a declared question, or the reply parser drops it
    (`extraction.parse_item_list` keeps declared item attributes only): the includes are Yes / No choices carrying `yes`,
    the copied words are text questions, the brand's copy a text question, the W+S words a text question."""
    def need(qid, where, kind, values=None):
        d = by_id.get(qid)
        if not d:
            _vthrow(f"{where} reads '{qid}', which is not a question (list_spec.attribute_definitions): the model's answer would be dropped.")
        if d.get("type") != kind:
            _vthrow(f"{where} reads '{qid}', which must be a {kind} question (it is {d.get('type')}).")
        if values is not None and not set(values) <= set(d.get("values") or []):
            _vthrow(f"{where} reads '{qid}', whose values must include {', '.join(values)}.")
    fm = ((pr.get("extras") or {}).get("from_model")) if isinstance(pr.get("extras"), dict) else None
    if isinstance(fm, dict):
        for inc, qid in (fm.get("includes") or {}).items():
            need(qid, f"extras.from_model.includes.{inc}", "choice", [fm.get("yes")])
        for k in ("copper_size", "insulation_thickness", "cable_spec", "length"):
            if k in fm:
                need(fm[k], f"extras.from_model.{k}", "text")
        # VRF-5 (owner R1): each accessory's Yes / No question; the safeguard's WHERE / wording / quantity questions per include
        for acc, qid in (fm.get("accessory_includes") or {}).items():
            need(qid, f"extras.from_model.accessory_includes.{acc}", "choice", [fm.get("yes")])
        sg = (pr.get("extras") or {}).get("safeguard")
        if isinstance(sg, dict):
            accs = set(fm.get("accessory_includes") or {})
            for inc, qid in list((fm.get("includes") or {}).items()) + list((fm.get("accessory_includes") or {}).items()):
                need(qid + sg["where_suffix"], f"extras.safeguard (where, {inc})", "choice", [sg["row_value"]])
                need(qid + sg["wording_suffix"], f"extras.safeguard (wording, {inc})", "choice")
                if inc in accs:
                    need(qid + sg["qty_suffix"], f"extras.safeguard (quantity, {inc})", "text")
        # VRF-7 (A2 / A3 / B8): the armoured Yes / No choices, the per-item length texts, the per-include BoQ-words texts
        for which, qid in (fm.get("armoured") or {}).items():
            need(qid, f"extras.from_model.armoured.{which}", "choice", [fm.get("yes")])
        for which, qid in (fm.get("length_by_item") or {}).items():
            need(qid, f"extras.from_model.length_by_item.{which}", "text")
        if isinstance(sg, dict) and sg.get("words_suffix"):
            for inc, qid in list((fm.get("includes") or {}).items()) + list((fm.get("accessory_includes") or {}).items()):
                need(qid + sg["words_suffix"], f"extras.safeguard (words, {inc})", "text")
        sc = (pr.get("extras") or {}).get("scope")
        if "scope" in fm:
            # VRF-6 K2: the "installation only, supply quoted on another row" option is the pricer's / the sheet's, never the model's
            need(fm["scope"], "extras.from_model.scope", "choice", [o for o in list((sc or {}).get("options") or []) if o != (sc or {}).get("install_only_normal")])
    if isinstance(pr.get("working_standby"), dict):
        need(pr["working_standby"]["attr"], "working_standby.attr", "text")
    # VRF-7: the prepare rules' questions (an implied include is a Yes / No choice; the armour safety net sets choices; the stated
    # setup reads a text)
    pp = ((pr.get("extras") or {}).get("prepare")) if isinstance(pr.get("extras"), dict) else None
    if isinstance(pp, dict):
        for n, ii in enumerate(pp.get("implied_includes") or []):
            need(ii["question"], f"extras.prepare.implied_includes[{n}].question", "choice", [ii["yes"]])
        if isinstance(pp.get("armour_words"), dict):
            for which, qid in pp["armour_words"]["attrs"].items():
                need(qid, f"extras.prepare.armour_words.attrs.{which}", "choice", [pp["armour_words"]["yes"]])
        if isinstance(pp.get("stated_setup"), dict):
            need(pp["stated_setup"]["attr"], "extras.prepare.stated_setup.attr", "text")
        if isinstance(pp.get("heat_words"), dict):
            need(pp["heat_words"]["attr"], "extras.prepare.heat_words.attr", "choice", [pp["heat_words"]["value"]])
        if isinstance(pp.get("discharge_words"), dict):
            need(pp["discharge_words"]["attr"], "extras.prepare.discharge_words.attr", "choice", list(pp["discharge_words"]["words"]))
        # VRF-8: the questions the review's reading rules read or set
        if isinstance(pp.get("feeder_length"), dict):
            need(pp["feeder_length"]["attr"], "extras.prepare.feeder_length.attr", "text")
        if isinstance(pp.get("breaker_words"), dict):
            need(pp["breaker_words"]["question"], "extras.prepare.breaker_words.question", "choice", [pp["breaker_words"]["yes"], pp["breaker_words"]["no"]])
        if isinstance(pp.get("connection_only"), dict):
            for inc, qid in pp["connection_only"]["questions"].items():
                need(qid, f"extras.prepare.connection_only.questions.{inc}", "choice", [pp["connection_only"]["no"]])
        if isinstance(pp.get("mode_nearest"), dict):
            need(pp["mode_nearest"]["attr"], "extras.prepare.mode_nearest.attr", "choice", [pp["mode_nearest"]["cool"], pp["mode_nearest"]["heat"]])
        if isinstance(pp.get("repeated_size"), dict):
            need(pp["repeated_size"]["attr"], "extras.prepare.repeated_size.attr", "text")
        if isinstance(pp.get("install_follows"), dict):
            for a in pp["install_follows"]["attrs"]:
                if a not in by_id:
                    _vthrow(f"extras.prepare.install_follows.attrs reads '{a}', which is not a question (list_spec.attribute_definitions).")
        if isinstance(pp.get("first_make_close"), dict):
            need(pp["first_make_close"]["attr"], "extras.prepare.first_make_close.attr", "choice", [pp["first_make_close"]["default"]])
            need(pp["first_make_close"]["from_attr"], "extras.prepare.first_make_close.from_attr", "text")
    for attr, d in (pr.get("defaults") or {}).items():
        ul = d.get("unlisted") if isinstance(d, dict) else None
        if isinstance(ul, dict) and "from_attr" in ul:
            need(ul["from_attr"], f"defaults.{attr}.unlisted.from_attr", "text")


def _validate_per_set(ps, pr, fams):
    """VRF-3a K2 -- `list_spec.pricing.per_set`. Every spelling must sit in a unit class (so the row prices); `counted`
    names priced families, three typed fields (covers with options naming sides, one count per side) and the lines."""
    loc = "list_spec.pricing.per_set"
    if not isinstance(ps, dict):
        _vthrow(f"{loc} must be an object.")
    unk = set(ps) - _PER_SET_KEYS
    if unk:
        _vthrow(f"{loc}: unknown key(s): {', '.join(sorted(unk))}.")
    units = ps.get("units")
    if not isinstance(units, list) or not units or not all(_nonempty_str(u) for u in units):
        _vthrow(f"{loc}.units must be a non-empty list of unit spellings.")
    known = {str(x).strip().lower().rstrip(".") for v in (pr.get("unit_classes") or {}).values() for x in (v or [])}
    for u in units:
        if u.strip().lower().rstrip(".") not in known:
            _vthrow(f"{loc}.units: '{u}' is in no unit class, so a row in it could not price; add it to the class it prices in.")
    if not _nonempty_str(ps.get("qty_label")):
        _vthrow(f"{loc}.qty_label must be a non-empty label.")
    bar = ps.get("bar")
    if not isinstance(bar, dict) or set(bar) != {"title", "line"} or not all(_nonempty_str(bar[k]) for k in bar):
        _vthrow(f"{loc}.bar needs exactly a title and a line.")
    c = ps.get("counted")
    if c is None:
        return
    cl = f"{loc}.counted"
    if not isinstance(c, dict) or not (_COUNTED_KEYS <= set(c) <= _COUNTED_KEYS | {"from_sheet", "defined"}):
        _vthrow(f"{cl} needs exactly {', '.join(sorted(_COUNTED_KEYS))} (and optionally from_sheet, defined).")
    # VRF-9 (S8): the row defines what one Set holds -> 1 piece per Set
    if "defined" in c:
        df = c["defined"]
        if not isinstance(df, dict) or set(df) != {"attr", "words", "line", "line_plain"} or not _nonempty_str(df.get("attr")):
            _vthrow(f"{cl}.defined needs exactly attr, words, line and line_plain.")
        _pattern(df["words"], f"{cl}.defined.words")
        _sentence(df, "line", f"{cl}.defined", ("{q}", "{E}"))
        _sentence(df, "line_plain", f"{cl}.defined")
    if not isinstance(c["families"], list) or not c["families"] or any(f not in fams for f in c["families"]):
        _vthrow(f"{cl}.families must be a non-empty list of families this category prices.")
    counts = c["counts"]
    if not isinstance(counts, list) or not counts:
        _vthrow(f"{cl}.counts must be a non-empty list of {{side, id, label, word}}.")
    sides = set()
    for x in counts:
        if not isinstance(x, dict) or not {"side", "id", "label", "word"} <= set(x) or set(x) - {"side", "id", "label", "word", "note"}:
            _vthrow(f"{cl}.counts entries need side, id, label and word (and an optional note).")
        if not all(_nonempty_str(x[k]) for k in ("side", "id", "label", "word")):
            _vthrow(f"{cl}.counts entries need non-empty side, id, label and word.")
        sides.add(x["side"])
    cov = c["covers"]
    if not isinstance(cov, dict) or not {"id", "label", "options"} <= set(cov) or set(cov) - {"id", "label", "options", "note"}:
        _vthrow(f"{cl}.covers needs id, label and options (and an optional note).")
    if not isinstance(cov["options"], list) or not cov["options"]:
        _vthrow(f"{cl}.covers.options must be a non-empty list of {{value, sides}}.")
    for o in cov["options"]:
        if (not isinstance(o, dict) or set(o) != {"value", "sides"} or not _nonempty_str(o["value"])
                or not isinstance(o["sides"], list) or not o["sides"] or any(sd not in sides for sd in o["sides"])):
            _vthrow(f"{cl}.covers.options: each needs a value and the sides it covers, each side one of the counts' sides.")
    tol = c["tolerance"]
    if (not isinstance(tol, dict) or set(tol) != {"share", "min"}
            or not all(isinstance(tol[k], (int, float)) and not isinstance(tol[k], bool) and tol[k] >= 0 for k in tol)):
        _vthrow(f"{cl}.tolerance needs a non-negative share and min (owner 17:39: +-10% or +-1 piece, whichever larger).")
    if not _nonempty_str(c["bar"]):
        _vthrow(f"{cl}.bar must be a non-empty title.")
    lines = c["lines"]
    if not isinstance(lines, dict) or set(lines) != _COUNTED_LINES or not all(_nonempty_str(lines[k]) for k in lines):
        _vthrow(f"{cl}.lines needs exactly {', '.join(sorted(_COUNTED_LINES))}, each a sentence.")
    if "{E}" not in lines["formula"] or "{parts}" not in lines["formula"]:
        _vthrow(f"{cl}.lines.formula must name {{parts}} and {{E}}.")
    if "{p}" not in lines["rounded"]:
        _vthrow(f"{cl}.lines.rounded must name {{p}} (the pieces rounded up to).")
    fs = c.get("from_sheet")
    if fs is not None:
        # VRF-4 (owner "q2 ok"): the unit counts added up from the sheet -- one family list per side of the counts, each a
        # family this category prices; the note naming {n} / {word} / {rows}, and the line for a sheet with none
        if not isinstance(fs, dict) or set(fs) != {"sides", "line", "none"}:
            _vthrow(f"{cl}.from_sheet needs exactly sides, line and none.")
        if not isinstance(fs["sides"], dict) or set(fs["sides"]) != sides:
            _vthrow(f"{cl}.from_sheet.sides must name exactly the counts' sides ({', '.join(sorted(sides))}).")
        for sd, fl in fs["sides"].items():
            if not isinstance(fl, list) or not fl or any(f not in fams for f in fl):
                _vthrow(f"{cl}.from_sheet.sides.{sd} must be a non-empty list of families this category prices.")
        if not _nonempty_str(fs["line"]) or not all(ph in fs["line"] for ph in ("{n}", "{word}", "{rows}")):
            _vthrow(f"{cl}.from_sheet.line must name {{n}}, {{word}} and {{rows}}.")
        if not _nonempty_str(fs["none"]) or "{word}" not in fs["none"]:
            _vthrow(f"{cl}.from_sheet.none must name {{word}}.")


def _validate_lot_units(lu, pr):
    """VRF-3a K2 -- `list_spec.pricing.lot_units`: whole-lot spellings (in no unit class: they never price), the bar and
    the line naming {unit}."""
    loc = "list_spec.pricing.lot_units"
    if not isinstance(lu, dict) or not (_LOT_KEYS <= set(lu) <= _LOT_KEYS | _LOT_OPTIONAL_KEYS):
        _vthrow(f"{loc} needs exactly units, bar and line (and optionally bar_by_unit, calculator_refuses).")
    # VRF-9 (S7): the calculator honours a picked whole-lot unit ("per HP") and refuses with the panel's line
    if "calculator_refuses" in lu and lu["calculator_refuses"] is not True:
        _vthrow(f"{loc}.calculator_refuses must be true (leave it out otherwise).")
    if "bar_by_unit" in lu and (not isinstance(lu["bar_by_unit"], dict) or not lu["bar_by_unit"] or not all(
            k in (lu.get("units") or []) and _nonempty_str(v) for k, v in lu["bar_by_unit"].items())):
        _vthrow(f"{loc}.bar_by_unit must map units of the list to a non-empty title.")
    if not isinstance(lu["units"], list) or not lu["units"] or not all(_nonempty_str(u) for u in lu["units"]):
        _vthrow(f"{loc}.units must be a non-empty list of unit spellings.")
    known = {str(x).strip().lower().rstrip(".") for v in (pr.get("unit_classes") or {}).values() for x in (v or [])}
    for u in lu["units"]:
        if u.strip().lower().rstrip(".") in known:
            _vthrow(f"{loc}.units: '{u}' is also in a unit class; a unit cannot both price and refuse.")
    if not _nonempty_str(lu["bar"]):
        _vthrow(f"{loc}.bar must be a non-empty title.")
    if not _nonempty_str(lu["line"]) or "{unit}" not in lu["line"]:
        _vthrow(f"{loc}.line must be a sentence naming {{unit}} (the unit as the row writes it).")
_SPLIT_CONDITION_KEYS = {"words", "line"}


def _validate_split(sp, pr, fams):
    """VRF-3a -- `list_spec.pricing.split`: the families whose composition is the helper's split into separate lines.
    Needs `compose` (the axis, the ceiling and the ranking are compose's) with `above_only` true -- a split that could
    go BELOW the row's total is the 60 -> 28 + 28 the owner's rule forbids. Every family named must be priced here."""
    loc = "list_spec.pricing.split"
    if not isinstance(sp, dict) or not sp:
        _vthrow(f"{loc} must be a non-empty object.")
    unk = set(sp) - _SPLIT_KEYS
    if unk:
        _vthrow(f"{loc}: unknown key(s): {', '.join(sorted(unk))}.")
    cp = pr.get("compose")
    if not isinstance(cp, dict):
        _vthrow(f"{loc} needs list_spec.pricing.compose (its axis, its ceiling and its ranking are compose's).")
    if cp.get("above_only") is not True:
        _vthrow(f"{loc} needs list_spec.pricing.compose.above_only true: a split never goes below the row's total "
                "(owner R-SPLIT-RULE: fewest units, exactly, else the smallest total above).")
    fl = sp.get("families")
    if not isinstance(fl, list) or not fl or not all(isinstance(f, str) and f.strip() for f in fl):
        _vthrow(f"{loc}.families must be a non-empty list of family names.")
    for f in fl:
        if f not in fams:
            _vthrow(f"{loc}.families names '{f}', which is not a family this category prices.")
    if "stated" in sp and not isinstance(sp["stated"], bool):
        _vthrow(f"{loc}.stated must be true or false.")
    if "conditions" in sp:
        c = sp["conditions"]
        if not isinstance(c, dict) or set(c) != _SPLIT_CONDITION_KEYS:
            _vthrow(f"{loc}.conditions needs exactly words and line.")
        if not isinstance(c["words"], list) or not c["words"]:
            _vthrow(f"{loc}.conditions.words must be a non-empty list of patterns.")
        for w in c["words"]:
            if not isinstance(w, str) or not w.strip():
                _vthrow(f"{loc}.conditions.words must hold non-empty patterns.")
            try:
                re.compile(w)
            except re.error as e:
                _vthrow(f"{loc}.conditions.words: '{w}' is not a valid pattern ({e}).")
        if not isinstance(c["line"], str) or "{said}" not in c["line"]:
            _vthrow(f"{loc}.conditions.line must be a sentence naming {{said}} (the condition as the row writes it).")
    # VRF-6 (F8 / Q4, QR-1 Q3)
    if "stated_times" in sp and not isinstance(sp["stated_times"], bool):
        _vthrow(f"{loc}.stated_times must be true or false.")
    # VRF-8 (W2 / W3): a written setup with an unstocked module -> the split rule on the total, said
    if "stated_not_stocked" in sp:
        sn = sp["stated_not_stocked"]
        if not isinstance(sn, dict) or set(sn) != {"line"}:
            _vthrow(f"{loc}.stated_not_stocked needs exactly line.")
        _sentence(sn, "line", f"{loc}.stated_not_stocked", ("{written}", "{missing}", "{total}"))
    if "split_over_top" in sp:
        so = sp["split_over_top"]
        if not isinstance(so, dict) or set(so) != {"line"}:
            _vthrow(f"{loc}.split_over_top needs exactly line.")
        _sentence(so, "line", f"{loc}.split_over_top", ("{module}", "{top}", "{layers}"))
    if "pair_first" in sp:
        pf = sp["pair_first"]
        # VRF-6 (owner QR-1 Q3 final, 2026-11-09 19:32): `single_unless_cheaper` -- the covering single stands unless a covering
        # pair is cheaper; its optional `single_line` is the working line when the single stands
        # ... `max_units` (2 = pairs) caps the set's units
        mu = pf.get("max_units") if isinstance(pf, dict) else None
        if (not isinstance(pf, dict) or not {"mode", "line"} <= set(pf) or not set(pf) <= {"mode", "line", "single_line", "max_units"}
                or pf.get("mode") not in ("cheaper", "always", "single_unless_cheaper")
                or (("single_line" in pf or "max_units" in pf) and pf.get("mode") != "single_unless_cheaper")
                or ("max_units" in pf and (isinstance(mu, bool) or not isinstance(mu, int) or mu < 2))):
            _vthrow(f"{loc}.pair_first needs mode ('cheaper' / 'always' / 'single_unless_cheaper') and line (single_line / max_units >= 2 only with single_unless_cheaper).")
        _sentence(pf, "line", f"{loc}.pair_first", ("{total}", "{layers}", "{up}"))
        if "single_line" in pf:
            _sentence(pf, "single_line", f"{loc}.pair_first", ("{total}", "{up}", "{layers}"))
    if "many_line" in sp and (not _nonempty_str(sp["many_line"]) or "{n}" not in sp["many_line"]):
        _vthrow(f"{loc}.many_line must be a sentence naming {{n}}.")


def _pricing_kinds(pr):
    """VRF-2b: every item kind a pricing block prices -- `kind` plus `extra_kinds` (a list of strings)."""
    extra = pr.get("extra_kinds") if isinstance(pr, dict) else None
    return {pr.get("kind")} | set(x for x in (extra or []) if isinstance(x, str))


def _validate_number_units(nid, u, by_id):
    """VRF-2b: the shape of `numbers[<nid>].units`. `unit_attr` names an attribute definition (each SKU's own unit);
    `words` maps each unit to its spellings; `base` is one of them; `convert` names, for every OTHER unit, the Pricing
    Input id holding how many of it make one `base` and that input's short label; `refuse_words` are the airflow
    spellings and `refuse` their sentence, carrying {said}."""
    loc = f"list_spec.pricing.numbers['{nid}'].units"
    if not isinstance(u, dict):
        _vthrow(f"{loc} must be an object.")
    unk = set(u) - _NUMBER_UNITS_KEYS
    if unk:
        _vthrow(f"{loc}: unknown key(s): {', '.join(sorted(unk))}.")
    if not isinstance(u.get("unit_attr"), str) or not u.get("unit_attr").strip():
        _vthrow(f"{loc}.unit_attr must name the SKU attribute each SKU's own unit is stored in.")
    words = u.get("words")
    if not isinstance(words, dict) or len(words) < 2 or not all(
            isinstance(k, str) and k.strip() and isinstance(v, list) and v and all(isinstance(w, str) and w.strip() for w in v)
            for k, v in words.items()):
        _vthrow(f"{loc}.words must map at least two units to non-empty lists of spellings.")
    seen = {}
    for k, v in words.items():
        for w in v:
            key = w.strip().lower()
            if key in seen and seen[key] != k:
                _vthrow(f"{loc}.words: the spelling '{w}' is declared for both {seen[key]} and {k}.")
            seen[key] = k
    if u.get("base") not in words:
        _vthrow(f"{loc}.base must be one of the units in words.")
    conv = u.get("convert")
    others = set(words) - {u["base"]}
    if not isinstance(conv, dict) or set(conv) != others:
        _vthrow(f"{loc}.convert must name every unit other than the base ({', '.join(sorted(others))}), and only those.")
    for k, c in conv.items():
        if not isinstance(c, dict) or set(c) != {"input", "label"} or not all(
                isinstance(c.get(x), str) and c.get(x).strip() for x in ("input", "label")):
            _vthrow(f"{loc}.convert['{k}'] must be {{input, label}}: the Pricing Input id and its short label.")
    rw = u.get("refuse_words")
    if not isinstance(rw, list) or not rw or not all(isinstance(w, str) and w.strip() for w in rw):
        _vthrow(f"{loc}.refuse_words must be a non-empty list of spellings.")
    if any(w.strip().lower() in seen for w in rw):
        _vthrow(f"{loc}.refuse_words must not repeat a unit spelling.")
    if not isinstance(u.get("refuse"), str) or "{said}" not in u["refuse"]:
        _vthrow(f"{loc}.refuse must be a sentence carrying {{said}} (the airflow as written).")


def number_units_inputs(pr):
    """VRF-2b: {Pricing Input id: [number reader ids]} for every `numbers[*].units.convert` input of a pricing block --
    the reach the used-by count and the impact panel read (csv_exporter). Never raises on a malformed block."""
    out = {}
    nums = (pr or {}).get("numbers") if isinstance(pr, dict) else None
    for nid, rd in (sorted(nums.items()) if isinstance(nums, dict) else []):
        conv = ((rd or {}).get("units") or {}).get("convert") if isinstance(rd, dict) else None
        for c in (conv.values() if isinstance(conv, dict) else []):
            iid = c.get("input") if isinstance(c, dict) else None
            if isinstance(iid, str) and iid:
                out.setdefault(iid, []).append(nid)
    return out
_PRICING_DERIVE_KEYS = {"attr", "families", "when", "then", "rule"}
# SLICE 8 (owner M-b): `override_when` -- a stated fact that DECIDES the pick whatever else the row said. Same
# five keys as `derive_when_none` on purpose; what differs is when it fires (that one fills a "None", this one
# REPLACES a stated value), so the shape check is deliberately shared and the SEMANTIC difference lives in the
# frontend module. Its `attr` need NOT be allow_none -- an override does not depend on the row saying nothing.
# SLICE 9 (owner A-6): `display` -- OPTIONAL, what the PANEL shows for the overridden field (the catalogue's
# own word for the thing the row now prices as). It never reaches the model and never reaches the matcher.
_PRICING_OVERRIDE_KEYS = {"attr", "families", "when", "then", "rule", "display"}
_PRICING_OVERRIDE_REQUIRED = {"attr", "families", "when", "then", "rule"}
# The interpreter steps an item-list pipeline may use. EXISTING vocabulary only -- no member here is a
# new step type; each is already implemented, tested and shipped on the config-level path.
#
# SLICE 12c widens it by TWO, and the widening is what makes an item-list category able to price from a
# PRICING INPUT at all:
#   * `rate_ref`  -- reads one stored input into ctx. Without it `list_spec.pricing` pipelines cannot see
#                    a Pricing Input, so Insulation could not read the aluminium / glass-cloth / GI
#                    numbers and every one of them would have had to stay a literal in the config -- the
#                    exact thing 12b(A) removed for Electrical.
#   * `component` -- a component whose `conditions` branch on the SELECTION. Insulation's cladding is one
#                    formula with a per-cladding parameter set (aluminium x overlap, glass cloth, the GI
#                    pair, a flat foil rate, zero); `component_ref` cannot express that because it reads
#                    ANOTHER ROW rather than branching on this one's answer.
#
# ⚠️ WIDENING A CLOSED ALLOWLIST IS ONLY SAFE BECAUSE THE TWO ARRIVE WITH THEIR SHAPE CHECKS, IN THIS
# SAME CHANGE (see `_validate_pricing_pipelines`). A member added here without its branch below would be
# accepted and never checked -- the "config key that validates but never executes" failure one level
# down, which is precisely what this file exists to prevent.
#
# ⚠️ MEASURED NO-OP FOR ADP, the only shipped item-list category: its `list_spec` pipelines use
# match_master_row (62), scale (124), roundup (64), component_ref (2) and sum_components (2) -- not one
# `rate_ref` and not one `component`. Widening the set cannot change what it already validates.
_PRICING_STEP_TYPES = {"match_master_row", "component_ref", "sum_components", "scale", "roundup",
                       "rate_ref", "component"}


def _validate_family_when_none(fwn, ucls, fams):
    """SLICE 12d-1a (owner R2) -- the shape of `list_spec.pricing.family_when_none`.

    `by_unit_class` maps a declared unit class to the PRICEABLE family a silent row of that class
    prices as; `when_words` (optional) lists, in order, {unit_class, words, family} rules that
    replace it where one of the words appears in the row or its headings; `rule` says whose ruling
    it is. The words are plain strings -- the frontend tests them as whole words, case-insensitive.
    Refused by name: an empty map, a class the category does not declare, a family that is not
    priceable (an alias, a no-SKU family, or unknown), an empty word list, a blank word."""
    loc = "list_spec.pricing.family_when_none"
    if not isinstance(fwn, dict):
        _vthrow(f"{loc} must be an object.")
    unk = set(fwn) - _PRICING_FWN_KEYS
    if unk:
        _vthrow(f"{loc}: unknown key(s): {', '.join(sorted(unk))}.")
    buc = fwn.get("by_unit_class")
    if not isinstance(buc, dict) or not buc:
        _vthrow(f"{loc}.by_unit_class must be a non-empty object of unit class -> family.")
    for cls_, fam in buc.items():
        if cls_ not in ucls:
            _vthrow(f"{loc}.by_unit_class names unit class '{cls_}', which unit_classes does not declare.")
        if not isinstance(fam, str) or fam not in fams:
            _vthrow(f"{loc}.by_unit_class['{cls_}'] must name a priceable family of this category.")
    if "when_words" in fwn:
        ww = fwn["when_words"]
        if not isinstance(ww, list) or not ww:
            _vthrow(f"{loc}.when_words, when present, must be a non-empty list.")
        for i, w in enumerate(ww):
            wloc = f"{loc}.when_words[{i}]"
            # DU-3 (R7): an optional `rule` -- the entry's own line
            # DU-3 (owner 2026-11-17 00:28): optional `existing_work_only` (true) + `otherwise_refuse` (a sentence)
            if not isinstance(w, dict) or not (_PRICING_FWN_WORD_KEYS <= set(w) <= _PRICING_FWN_WORD_KEYS | {"rule", "existing_work_only", "otherwise_refuse"}):
                _vthrow(f"{wloc} must carry exactly unit_class / words / family (and optionally rule / existing_work_only / otherwise_refuse).")
            if "existing_work_only" in w and w["existing_work_only"] is not True:
                _vthrow(f"{wloc}.existing_work_only, when present, must be true.")
            if "otherwise_refuse" in w and not ("existing_work_only" in w and isinstance(w["otherwise_refuse"], str) and w["otherwise_refuse"].strip()):
                _vthrow(f"{wloc}.otherwise_refuse must be a non-empty sentence, and only beside existing_work_only.")
            if "rule" in w and not (isinstance(w["rule"], str) and w["rule"].strip()):
                _vthrow(f"{wloc}.rule must be a non-empty sentence.")
            if w["unit_class"] not in ucls:
                _vthrow(f"{wloc}.unit_class '{w['unit_class']}' is not a declared unit class.")
            if not isinstance(w["words"], list) or not w["words"] or not all(
                    isinstance(x, str) and x.strip() for x in w["words"]):
                _vthrow(f"{wloc}.words must be a non-empty list of non-empty strings.")
            if not isinstance(w["family"], str) or w["family"] not in fams:
                _vthrow(f"{wloc}.family must name a priceable family of this category.")
    if not isinstance(fwn.get("rule"), str) or not fwn["rule"].strip():
        _vthrow(f"{loc}.rule must be a non-empty string saying whose ruling it is.")


def _validate_value_map(vm, by_id, choice_attrs, fams):
    """SLICE 12d-1a (owner R4) -- the shape of `list_spec.pricing.value_map`: a list of rules, each
    naming a CHOICE attribute of this category, the PRICEABLE families it applies to, the stated
    value (`from`, one of the attribute's own values) and EXACTLY ONE of `to` (another of its values,
    which then prices) or `refuse` (the sentence the item refuses with); `rule` says whose ruling it
    is; `display` (optional) is the word the panel shows. Refused by name otherwise, and an EMPTY
    list is a mistake, never an inert key."""
    loc = "list_spec.pricing.value_map"
    if not isinstance(vm, list):
        _vthrow(f"{loc} must be a list.")
    if not vm:
        _vthrow(f"{loc} must be a non-empty list.")
    for i, r in enumerate(vm):
        rloc = f"{loc}[{i}]"
        if not isinstance(r, dict):
            _vthrow(f"{rloc} must be an object.")
        unk = set(r) - _PRICING_VALUE_MAP_KEYS
        if unk:
            _vthrow(f"{rloc}: unknown key(s): {', '.join(sorted(unk))}.")
        if _PRICING_VALUE_MAP_REQUIRED - set(r):
            _vthrow(f"{rloc} must carry attr / families / from / rule.")
        if r["attr"] not in choice_attrs:
            _vthrow(f"{rloc}.attr must be a choice attribute of this category.")
        vals = by_id[r["attr"]].get("values") or []
        if r["from"] not in vals:
            _vthrow(f"{rloc}.from must be one of the attribute's values.")
        if ("to" in r) == ("refuse" in r):
            _vthrow(f"{rloc} must carry exactly one of to / refuse.")
        if "to" in r:
            if r["to"] not in vals:
                _vthrow(f"{rloc}.to must be one of the attribute's values.")
            if r["to"] == r["from"]:
                _vthrow(f"{rloc}.to must differ from from.")
        if "refuse" in r and (not isinstance(r["refuse"], str) or not r["refuse"].strip()):
            _vthrow(f"{rloc}.refuse must be a non-empty string.")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must list priceable families.")
        if not isinstance(r["rule"], str) or not r["rule"].strip():
            _vthrow(f"{rloc}.rule must be a non-empty string.")
        if "display" in r and (not isinstance(r["display"], str) or not r["display"].strip()):
            _vthrow(f"{rloc}.display must be a non-empty string.")


def _validate_family_text(ft, family_vals, fams, by_id=None, read_by_pricing=None):
    """SLICE 12e-2 (owner Q16 / Q15 / Q18, 2026-10-10) -- the shape of `list_spec.pricing.family_text`:
    how a family answer written AS THE BoQ WRITES IT is read by the ONE reader
    (`itemListPricing.readFamilyText`), on the calculator's typed "Other..." box today and on the
    12e-4 model path tomorrow.

      map      [{from, to, rule}]      a spelling that PRICES AS a stocked family (GI -> MS), with the
                                       `line` said under the field; `from` is never itself a family
                                       value (a stocked spelling needs no map) and never repeated;
                                       `to` is a PRICEABLE family.
      refuse   [{from, refuse, rule}]  a spelling that REFUSES with its own sentence (SS); `from` is
                                       never a family value and never a `map` spelling.
      line     "BoQ says {from} -> priced as {to} ..."  the template every map entry is said with.
      from_row {rule, refuse}          OPTIONAL: when the answer is absent / "None", the family and map
                                       words found in the row's own text decide -- all on ONE family
                                       prices as it, two different ones refuse with `refuse`, which
                                       carries {types} for the names found.

      from_attr "<item attribute id>"  OPTIONAL (SLICE 12e-4b, owner D-3): the TEXT item definition that carries
                                       the family AS WRITTEN. It is read ONLY when the family answer itself
                                       is absent and `from_row` named none, so it must be a definition of
                                       this category, of type `text`, and neither the family attribute nor
                                       anything the pricing matches on (a SKU attribute or a number's source)
                                       -- an attribute the matcher reads cannot also be the family's fallback.
                                       It MAY be listed in `panel_readonly`: it is shown, never typed.

    Refused by name otherwise; an empty map is a mistake, never an inert key."""
    loc = "list_spec.pricing.family_text"
    if not isinstance(ft, dict):
        _vthrow(f"{loc} must be an object.")
    unk = set(ft) - _PRICING_FAMILY_TEXT_KEYS
    if unk:
        _vthrow(f"{loc}: unknown key(s): {', '.join(sorted(unk))}.")
    if "map" not in ft or "line" not in ft:
        _vthrow(f"{loc} must carry map and line.")
    mp = ft["map"]
    if not isinstance(mp, list) or not mp:
        _vthrow(f"{loc}.map must be a non-empty list.")
    seen = set()
    for i, m in enumerate(mp):
        mloc = f"{loc}.map[{i}]"
        if not isinstance(m, dict) or set(m) != _PRICING_FAMILY_TEXT_MAP_KEYS:
            _vthrow(f"{mloc} must carry exactly from / to / rule.")
        frm = m["from"]
        if not isinstance(frm, str) or not frm.strip():
            _vthrow(f"{mloc}.from must be a non-empty spelling.")
        key = frm.strip().casefold()
        if key in {v.strip().casefold() for v in family_vals}:
            _vthrow(f"{mloc}.from '{frm}' is already a family value; a stocked spelling needs no map.")
        if key in seen:
            _vthrow(f"{mloc}.from '{frm}' is mapped twice.")
        seen.add(key)
        if not isinstance(m["to"], str) or m["to"] not in fams:
            _vthrow(f"{mloc}.to must name a priceable family of this category.")
        if not isinstance(m["rule"], str) or not m["rule"].strip():
            _vthrow(f"{mloc}.rule must be a non-empty string saying whose ruling it is.")
    line = ft["line"]
    if not isinstance(line, str) or "{from}" not in line or "{to}" not in line:
        _vthrow(f"{loc}.line must be a sentence carrying {{from}} and {{to}}.")
    if "refuse" in ft:
        rf = ft["refuse"]
        unless_seen = set()
        if not isinstance(rf, list) or not rf:
            _vthrow(f"{loc}.refuse, when present, must be a non-empty list.")
        for i, r in enumerate(rf):
            rloc = f"{loc}.refuse[{i}]"
            # DU-3 (Case 12): an optional `unless` regular expression -- the entry is skipped when the words match it
            if not isinstance(r, dict) or not (_PRICING_FAMILY_TEXT_REFUSE_KEYS <= set(r) <= _PRICING_FAMILY_TEXT_REFUSE_KEYS | {"unless"}):
                _vthrow(f"{rloc} must carry exactly from / refuse / rule (and optionally unless).")
            if "unless" in r:
                try:
                    re.compile(r["unless"])
                except (re.error, TypeError):
                    _vthrow(f"{rloc}.unless must be a regular expression.")
            frm = r["from"]
            if not isinstance(frm, str) or not frm.strip():
                _vthrow(f"{rloc}.from must be a non-empty spelling.")
            key = frm.strip().casefold()
            if key in {v.strip().casefold() for v in family_vals}:
                _vthrow(f"{rloc}.from '{frm}' is a family value and cannot refuse.")
            # a spelling may repeat ONLY after an entry that carries `unless` (Case 12: butterfly valves unless a duct, then the duct)
            if key in seen and key not in unless_seen:
                _vthrow(f"{rloc}.from '{frm}' is already mapped; a spelling prices or refuses, never both.")
            seen.add(key)
            if "unless" in r:
                unless_seen.add(key)
            else:
                unless_seen.discard(key)
            if not isinstance(r["refuse"], str) or not r["refuse"].strip():
                _vthrow(f"{rloc}.refuse must be a non-empty sentence.")
            if not isinstance(r["rule"], str) or not r["rule"].strip():
                _vthrow(f"{rloc}.rule must be a non-empty string saying whose ruling it is.")
    if "from_row" in ft:
        fr = ft["from_row"]
        if not isinstance(fr, dict) or set(fr) != _PRICING_FAMILY_TEXT_FROM_ROW_KEYS:
            _vthrow(f"{loc}.from_row must carry exactly rule / refuse.")
        if not isinstance(fr["refuse"], str) or "{types}" not in fr["refuse"]:
            _vthrow(f"{loc}.from_row.refuse must be a sentence carrying {{types}}.")
        if not isinstance(fr["rule"], str) or not fr["rule"].strip():
            _vthrow(f"{loc}.from_row.rule must be a non-empty string saying whose ruling it is.")
    if "from_attr" in ft:
        fa = ft["from_attr"]
        if not isinstance(fa, str) or not fa.strip():
            _vthrow(f"{loc}.from_attr must be an item attribute id.")
        if fa not in (by_id or {}):
            _vthrow(f"{loc}.from_attr names '{fa}', which is not an item attribute of this category.")
        if fa in (read_by_pricing or set()):
            _vthrow(f"{loc}.from_attr: '{fa}' is read by the pricing and cannot carry the family as written.")
        if by_id[fa].get("type") != "text":
            _vthrow(f"{loc}.from_attr: '{fa}' must be a text definition.")


def _read_by_pricing(spec, sku_attrs, numbers):
    """The attributes a pricing rule reads: SKU attributes, every `numbers` source and the family attribute."""
    out = set(sku_attrs) | {src for n in numbers.values() for src in (n.get("from") or [])}
    if spec.get("family_attribute_id"):
        out.add(spec["family_attribute_id"])
    return out


def _as_written_text_attr(fa, loc, by_id, read_by_pricing):
    """A text definition of this category that no pricing rule matches on -- the words AS WRITTEN. It MAY be listed
    in `panel_readonly` (shown, never typed): that is the ruled shape (the `family_text.from_attr` precedent)."""
    if not isinstance(fa, str) or not fa.strip():
        _vthrow(f"{loc} must be an item attribute id.")
    if fa not in by_id:
        _vthrow(f"{loc} names '{fa}', which is not an item attribute of this category.")
    if fa in read_by_pricing:
        _vthrow(f"{loc}: '{fa}' is read by the pricing and cannot carry words as written.")
    if by_id[fa].get("type") != "text":
        _vthrow(f"{loc}: '{fa}' must be a text definition.")


def _item_pipelines(pr, cfg):
    """Every pipeline the item-list pricer can run for this category: each family unit's own, and the config's."""
    out = list(((cfg or {}).get("pipelines") or {}).values())
    for f in (pr.get("families") or {}).values():
        for u in ((f or {}).get("units") or {}).values():
            out.extend(((u or {}).get("pipelines") or {}).values())
    return [p for p in out if isinstance(p, dict)]


def _validate_outer_surface(cp, pr, cfg, by_id, numbers, sku_attrs):
    """SLICE 12e-5b (owner R7, 2026-10-15: "the dia is 50+2*32=114 mm") -- `compose.outer_surface`: on the OUTER layer
    of a composition the pricer hands the pipelines `attr` = the pipe size as read + 2 x the TOTAL thickness, and runs
    them with `girth_step` in place of the scale step producing the same `result`. `attr` is a RUN-ONLY value, so it
    must not collide with an item attribute; `girth_step` must read it, and must replace a step that exists (a
    step replacing nothing is the "validates but never executes" failure)."""
    loc = "list_spec.pricing.compose.outer_surface"
    osf = cp["outer_surface"]
    if not isinstance(osf, dict) or set(osf) != _PRICING_OUTER_SURFACE_KEYS:
        _vthrow(f"{loc} needs exactly attr, pipe, thickness and girth_step.")
    a = osf["attr"]
    if not isinstance(a, str) or not a.strip():
        _vthrow(f"{loc}.attr must be a non-empty id.")
    if a in by_id or a in sku_attrs or a == pr.get("unit_class_attr"):
        _vthrow(f"{loc}.attr '{a}' collides with an attribute of this category; it is a value the pricer hands the "
                "pipelines for one run, never an item attribute.")
    if osf["thickness"] != cp["attr"]:
        _vthrow(f"{loc}.thickness must be the composed axis '{cp['attr']}'.")
    if osf["pipe"] not in numbers or osf["pipe"] == cp["attr"]:
        _vthrow(f"{loc}.pipe '{osf['pipe']}' must be a size axis of this category other than the composed one.")
    gs = osf["girth_step"]
    if not isinstance(gs, dict) or gs.get("step") != "scale":
        _vthrow(f"{loc}.girth_step must be a scale step.")
    for key in ("target", "result", "formula"):
        if not isinstance(gs.get(key), str) or not gs.get(key):
            _vthrow(f"{loc}.girth_step needs a string '{key}'.")
    _validate_params(gs.get("params"), f"{loc}.girth_step")
    reads = [v for k, v in (gs.get("params") or {}).items() if k.endswith(_FROM_ATTR_SUFFIX)]
    if reads != [a]:
        _vthrow(f"{loc}.girth_step must read the outer diameter through exactly one _from_attr naming '{a}'.")
    produced = {st.get("result") for p in _item_pipelines(pr, cfg) for st in (p.get("steps") or [])
                if isinstance(st, dict) and st.get("step") == "scale"}
    if gs["result"] not in produced:
        _vthrow(f"{loc}.girth_step.result '{gs['result']}' is produced by no scale step of this category's pipelines "
                "-- it would replace nothing.")


def _validate_choice_text(ct, by_id, choice_attrs, read_by_pricing):
    """SLICE 12e-5b (owner R2) -- `list_spec.pricing.choice_text`: entries {attr, from_attr, words, gauge_pattern?,
    to_by_gauge?, default_to, line, unlisted_line, rule}. `attr` a choice SKU attribute; every option named one of its
    values; `from_attr` a text definition no pricing rule matches on; the gauge pattern compiles and captures; the
    lines carry their placeholders."""
    loc = "list_spec.pricing.choice_text"
    if not isinstance(ct, list) or not ct:
        _vthrow(f"{loc} must be a non-empty list of entries.")
    for i, e in enumerate(ct):
        el = f"{loc}[{i}]"
        if not isinstance(e, dict):
            _vthrow(f"{el} must be an object.")
        unk = set(e) - _PRICING_CHOICE_TEXT_KEYS
        if unk:
            _vthrow(f"{el}: unknown key(s): {', '.join(sorted(unk))}.")
        missing = _PRICING_CHOICE_TEXT_REQUIRED - set(e)
        if missing:
            _vthrow(f"{el} needs {', '.join(sorted(missing))}.")
        if e["attr"] not in choice_attrs:
            _vthrow(f"{el}.attr '{e['attr']}' is not a choice SKU attribute of this category.")
        vals = by_id[e["attr"]].get("values") or []
        _as_written_text_attr(e["from_attr"], f"{el}.from_attr", by_id, read_by_pricing)
        w = e["words"]
        if not isinstance(w, list) or not w or not all(isinstance(x, str) and x.strip() for x in w):
            _vthrow(f"{el}.words must be a non-empty list of words.")
        if e["default_to"] not in vals:
            _vthrow(f"{el}.default_to '{e['default_to']}' is not one of '{e['attr']}'s values.")
        if ("gauge_pattern" in e) != ("to_by_gauge" in e):
            _vthrow(f"{el}: gauge_pattern and to_by_gauge go together.")
        if "gauge_pattern" in e:
            gp = e["gauge_pattern"]
            try:
                groups = re.compile(gp).groups if isinstance(gp, str) and gp else 0
            except re.error:
                groups = 0
            if groups < 1:
                _vthrow(f"{el}.gauge_pattern must be a pattern whose first group is the gauge as written.")
            tg = e["to_by_gauge"]
            if not isinstance(tg, dict) or not tg or not all(isinstance(k, str) and k for k in tg):
                _vthrow(f"{el}.to_by_gauge must map each gauge as written to an option.")
            for k, v in tg.items():
                if v not in vals:
                    _vthrow(f"{el}.to_by_gauge['{k}'] '{v}' is not one of '{e['attr']}'s values.")
        for key, marks in (("line", ("{from}", "{to}")), ("unlisted_line", ("{from}",))):
            v = e[key]
            if not isinstance(v, str) or not all(m in v for m in marks):
                _vthrow(f"{el}.{key} must be a sentence carrying {' and '.join(marks)}.")
        if not isinstance(e["rule"], str) or not e["rule"].strip():
            _vthrow(f"{el}.rule must be a non-empty string.")


_NUMBERS_OF_CURRENT = None   # VP-1 (N4): the numbers of the config being validated, for `to_by_size.attr` (set by the caller)


def _validate_material_text(mt, by_id, family_vals, fams, ucls, read_by_pricing):
    """SLICE 12e-5b (owner R5) -- `list_spec.pricing.material_text`: {from_attr, when_family, map}. `when_family` are
    family values; each map entry needs every `all_of` group to hit, and prices as a PRICEABLE family per unit class."""
    loc = "list_spec.pricing.material_text"
    if not isinstance(mt, dict) or set(mt) != _PRICING_MATERIAL_TEXT_KEYS:
        _vthrow(f"{loc} needs exactly from_attr, when_family and map.")
    _as_written_text_attr(mt["from_attr"], f"{loc}.from_attr", by_id, read_by_pricing)
    wf = mt["when_family"]
    if not isinstance(wf, list) or not wf or not all(isinstance(f, str) and f in family_vals for f in wf):
        _vthrow(f"{loc}.when_family must list family values.")
    mp = mt["map"]
    if not isinstance(mp, list) or not mp:
        _vthrow(f"{loc}.map must be a non-empty list of entries.")
    for i, e in enumerate(mp):
        el = f"{loc}.map[{i}]"
        if not isinstance(e, dict) or not (_PRICING_MATERIAL_MAP_KEYS <= set(e) <= _PRICING_MATERIAL_MAP_KEYS | _PRICING_MATERIAL_MAP_OPTIONAL_KEYS):
            _vthrow(f"{el} needs exactly all_of, to_by_unit_class, line and rule (and optionally only_words, to_by_size).")
        if "only_words" in e and (not isinstance(e["only_words"], list) or not e["only_words"]
                                  or not all(isinstance(x, str) and x.strip() for x in e["only_words"])):
            _vthrow(f"{el}.only_words must be a non-empty list of words.")
        if "to_by_size" in e:
            z = e["to_by_size"]
            if not isinstance(z, dict) or set(z) != {"attr", "at_most", "small", "large"}:
                _vthrow(f"{el}.to_by_size needs exactly attr, at_most, small and large.")
            if z["attr"] not in (_NUMBERS_OF_CURRENT or {}):
                _vthrow(f"{el}.to_by_size.attr '{z['attr']}' is not a number this category reads (list_spec.pricing.numbers).")
            if not _is_finite_number(z["at_most"]) or isinstance(z["at_most"], bool) or z["at_most"] <= 0:
                _vthrow(f"{el}.to_by_size.at_most must be a positive number.")
            for k in ("small", "large"):
                if z[k] not in fams:
                    _vthrow(f"{el}.to_by_size.{k} '{z[k]}' is not a priceable family of this category.")
        ao = e["all_of"]
        if (not isinstance(ao, list) or not ao or not all(
                isinstance(g, list) and g and all(isinstance(x, str) and x.strip() for x in g) for g in ao)):
            _vthrow(f"{el}.all_of must be a non-empty list of non-empty word lists.")
        tu = e["to_by_unit_class"]
        if not isinstance(tu, dict) or not tu:
            _vthrow(f"{el}.to_by_unit_class must map unit classes to families.")
        for uc, fam in tu.items():
            if uc not in ucls:
                _vthrow(f"{el}.to_by_unit_class: '{uc}' is not a unit class of this category.")
            if fam not in fams:
                _vthrow(f"{el}.to_by_unit_class['{uc}'] '{fam}' is not a priceable family of this category.")
        if not isinstance(e["line"], str) or "{to}" not in e["line"]:
            _vthrow(f"{el}.line must be a sentence carrying {{to}}.")
        if not isinstance(e["rule"], str) or not e["rule"].strip():
            _vthrow(f"{el}.rule must be a non-empty string.")


def _validate_list_pricing(spec, by_id, family_vals, cfg):
    """SLICE 5: the shape of `list_spec.pricing` -- the ADP pricing rules as CONFIG. Every attribute a rule names
    is checked in the namespace it reads from: a SKU attribute (a `numbers` key, a `choice_attrs` entry or the
    projected `unit_class_attr`), a model text attribute (`numbers[*].from` must name a `text` item def), a family
    (a family-attribute value, or an alias target that is one), a unit class (a `unit_classes` key). Every pipeline
    step is one of the existing interpreter steps, with the same per-step shape checks the config-level pipelines
    get. A block that names nothing wrong but is absent is byte-identical to before (the key is optional)."""
    pr = spec.get("pricing")
    if not isinstance(pr, dict):
        _vthrow("list_spec.pricing must be an object.")
    unknown = set(pr.keys()) - _PRICING_KEYS
    if unknown:
        _vthrow(f"list_spec.pricing: unknown key(s): {', '.join(sorted(unknown))}.")
    for key in ("kind", "unit_class_attr"):
        if not isinstance(pr.get(key), str) or not pr.get(key).strip():
            _vthrow(f"list_spec.pricing.{key} must be a non-empty string.")
    kinds = cfg.get("item_kinds") or []
    if pr["kind"] not in kinds:
        _vthrow(f"list_spec.pricing.kind '{pr['kind']}' is not one of the config's item_kinds.")
    # VRF-2b (Q2): `extra_kinds` -- each one of the config's item_kinds, never the pricing kind, no repeats
    if "extra_kinds" in pr:
        ek = pr["extra_kinds"]
        if not isinstance(ek, list) or not ek or not all(isinstance(x, str) and x.strip() for x in ek) or len(set(ek)) != len(ek):
            _vthrow("list_spec.pricing.extra_kinds must be a non-empty list of distinct item kinds.")
        for x in ek:
            if x == pr["kind"]:
                _vthrow(f"list_spec.pricing.extra_kinds repeats the pricing kind '{x}'.")
            if x not in kinds:
                _vthrow(f"list_spec.pricing.extra_kinds: '{x}' is not one of the config's item_kinds.")
    ucls = pr.get("unit_classes")
    if not isinstance(ucls, dict) or not ucls or not all(
        isinstance(k, str) and isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v) for k, v in ucls.items()
    ):
        _vthrow("list_spec.pricing.unit_classes must map each class to a non-empty list of unit spellings.")
    if pr["unit_class_attr"] in by_id:
        _vthrow(f"list_spec.pricing.unit_class_attr '{pr['unit_class_attr']}' collides with an item attribute definition.")
    uw = pr.get("unit_words")
    if uw is not None and (not isinstance(uw, dict) or set(uw) - set(ucls) or not all(isinstance(v, str) and v for v in uw.values())):
        _vthrow("list_spec.pricing.unit_words must name unit classes only, each with a word.")
    # VRF-2b (QR-2 A): `unit_lines` -- a declared unit spelling -> the line its rows carry
    if "unit_lines" in pr:
        ul = pr["unit_lines"]
        spellings = {_norm_unit_spelling(x) for v in ucls.values() for x in v}
        if not isinstance(ul, dict) or not ul or not all(isinstance(k, str) and isinstance(v, str) and v.strip() for k, v in ul.items()):
            _vthrow("list_spec.pricing.unit_lines must map unit spellings to a non-empty line.")
        for k in ul:
            if _norm_unit_spelling(k) not in spellings:
                _vthrow(f"list_spec.pricing.unit_lines: '{k}' is not a unit_classes spelling.")
    # SLICE 11: `unit_factors` -- a unit of a declared class quoted in a DIFFERENT unit of it. The factor
    # scales the RATE to that unit; `word` is how the note names it. A factor of 1 is a SYNONYM and belongs
    # in `unit_classes`, so it is refused here -- otherwise one unit could be declared twice, in two places,
    # and the reader would silently pick one.
    uf = pr.get("unit_factors")
    if uf is not None:
        if not isinstance(uf, dict) or not uf:
            _vthrow("list_spec.pricing.unit_factors must be a non-empty object of unit spelling -> {class, factor, word}.")
        known = set()
        for cls_spellings in ucls.values():
            known |= {_norm_unit_spelling(s) for s in cls_spellings}
        for spelling, d in uf.items():
            if not isinstance(spelling, str) or not spelling.strip():
                _vthrow("list_spec.pricing.unit_factors: every key must be a non-empty unit spelling.")
            if not isinstance(d, dict):
                _vthrow(f"list_spec.pricing.unit_factors['{spelling}'] must be an object.")
            unk = set(d) - _PRICING_UNIT_FACTOR_KEYS
            if unk:
                _vthrow(f"list_spec.pricing.unit_factors['{spelling}']: unknown key(s): {', '.join(sorted(unk))}.")
            if d.get("class") not in ucls:
                _vthrow(f"list_spec.pricing.unit_factors['{spelling}'].class must name a unit_classes key.")
            f = d.get("factor")
            if not isinstance(f, (int, float)) or isinstance(f, bool) or not (f > 0):
                _vthrow(f"list_spec.pricing.unit_factors['{spelling}'].factor must be a positive number.")
            if float(f) == 1.0:
                _vthrow(f"list_spec.pricing.unit_factors['{spelling}'].factor 1 is a synonym -- declare it in unit_classes instead.")
            if not isinstance(d.get("word"), str) or not d["word"].strip():
                _vthrow(f"list_spec.pricing.unit_factors['{spelling}'] needs a word naming the unit.")
            if _norm_unit_spelling(spelling) in known:
                _vthrow(f"list_spec.pricing.unit_factors['{spelling}'] is already a unit_classes spelling -- a unit is declared in one place only.")
    # numbers: SKU attribute <- the model's text attributes
    numbers = pr.get("numbers")
    # VAV-1 (B6): an EMPTY object is a category whose SKUs match on choices only (VAV Box: shape / type / integrator / CFM band;
    # Sensors: the family alone) -- the client's spec reader already takes `{}` (itemListPricing.ts `!p.numbers` is false for it).
    # A missing key or a non-object is still refused.
    if not isinstance(numbers, dict):
        _vthrow("list_spec.pricing.numbers must be an object.")
    text_ids = {i for i, d in by_id.items() if d.get("type") == "text"}
    for nid, rd in numbers.items():
        if not isinstance(rd, dict):
            _vthrow(f"list_spec.pricing.numbers['{nid}'] must be an object.")
        unk = set(rd) - _PRICING_NUMBER_KEYS
        if "units" in rd and not unk:
            _validate_number_units(nid, rd["units"], by_id)
        if unk:
            _vthrow(f"list_spec.pricing.numbers['{nid}']: unknown key(s): {', '.join(sorted(unk))}.")
        if "rules_page_line" in rd:   # CAT-1: the ruled rules-page sentence, shown as written
            _sentence(rd, "rules_page_line", f"list_spec.pricing.numbers['{nid}']")
        frm = rd.get("from")
        if "typed_only" in rd and rd["typed_only"] is not True:
            _vthrow(f"list_spec.pricing.numbers['{nid}'].typed_only must be exactly true, or be omitted.")
        if rd.get("typed_only") is True:
            # ADP-1: ONE typed box, named by an id that is NOT a definition -- a definition would put the question in
            # the model's request, which is exactly what `typed_only` exists to avoid
            if not isinstance(frm, list) or len(frm) != 1 or not isinstance(frm[0], str) or not frm[0] or frm[0] in by_id:
                _vthrow(f"list_spec.pricing.numbers['{nid}'].from must name exactly one typed box that is not an item attribute definition (typed_only).")
            if not isinstance(rd.get("label"), str) or not rd["label"].strip():
                _vthrow(f"list_spec.pricing.numbers['{nid}'] is typed_only and needs a label for its box.")
        elif not isinstance(frm, list) or not frm or not all(isinstance(f, str) and f in text_ids for f in frm):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].from must list text item attribute definitions.")
        if "length_from" in rd and (rd.get("typed_only") is not True or rd["length_from"] not in text_ids):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].length_from needs typed_only: true and must name a text item attribute definition.")
        if "box_side" in rd and (rd["box_side"] not in _PRICING_BOX_SIDES or "length_from" not in rd or rd.get("unit") != "mm"):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].box_side must be length / width / height, with length_from and unit mm.")
        if "face_side" in rd and (rd["face_side"] not in _PRICING_FACE_SIDES or "length_from" not in rd or rd.get("unit") != "mm"
                                  or "box_side" in rd):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].face_side must be width / height, with typed_only, length_from and unit mm, and never beside box_side.")
        if "label" in rd and (not isinstance(rd["label"], str) or not rd["label"].strip()):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].label must be a non-empty string.")
        if "offered" in rd:
            off = rd["offered"]
            if (rd.get("typed_only") is not True or not isinstance(off, list) or not off
                    or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 for x in off) or len(set(off)) != len(off)):
                _vthrow(f"list_spec.pricing.numbers['{nid}'].offered must be a non-empty list of distinct positive numbers, on a typed_only box.")
            if (pr.get("panel_controls") or {}).get(nid) != "dropdown_or_other":
                _vthrow(f"list_spec.pricing.numbers['{nid}'].offered needs panel_controls['{nid}'] = 'dropdown_or_other' (the values plus 'Other...').")
        if "not_stocked" in rd and (not isinstance(rd["not_stocked"], str) or not rd["not_stocked"].strip()):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].not_stocked must be a non-empty sentence.")
        if "bare_above_largest" in rd and (rd["bare_above_largest"] != "refuse" or rd.get("inches") is not True):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].bare_above_largest must be 'refuse', on a reader with inches: true.")
        if "unit" in rd and rd["unit"] not in _PRICING_NUMBER_UNITS:
            _vthrow(f"list_spec.pricing.numbers['{nid}'].unit must be one of {sorted(_PRICING_NUMBER_UNITS)}, or be omitted.")
        if not isinstance(rd.get("name"), str) or not rd.get("name"):
            _vthrow(f"list_spec.pricing.numbers['{nid}'] needs a name.")
        for bkey in ("square", "ratio"):
            if bkey in rd and not isinstance(rd[bkey], bool):
                _vthrow(f"list_spec.pricing.numbers['{nid}'].{bkey} must be true or false.")
        if "reject_tokens" in rd and (not isinstance(rd["reject_tokens"], list) or not all(isinstance(t, str) and t for t in rd["reject_tokens"])):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].reject_tokens must be a list of strings.")
        if "inches" in rd and rd["inches"] is not True:
            _vthrow(f"list_spec.pricing.numbers['{nid}'].inches must be exactly true, or be omitted.")
        if "reject_below" in rd and not _is_finite_number(rd["reject_below"]):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].reject_below must be a finite number.")
        if "range" in rd and rd["range"] != "max":
            _vthrow(f"list_spec.pricing.numbers['{nid}'].range must be 'max'.")
        if "several" in rd and rd["several"] != "highest":
            _vthrow(f"list_spec.pricing.numbers['{nid}'].several must be 'highest', or be omitted.")
        # SLICE 9 (A-1): an axis index, 1..3. A `component` on a reader whose `from` names several attributes is
        # refused: the phrase must come from ONE field, or which field an axis came from would be ambiguous.
        if "component" in rd:
            if rd["component"] not in (1, 2, 3) or isinstance(rd["component"], bool):
                _vthrow(f"list_spec.pricing.numbers['{nid}'].component must be 1, 2 or 3 (width, height, depth).")
            if len(frm) != 1:
                _vthrow(f"list_spec.pricing.numbers['{nid}'].component needs exactly one `from` attribute.")
        # SLICE 12e-2 (owner Q14): a second inch conversion is meaningful only on an axis that READS inches,
        # and it must differ from the exact 25.4 (the same number twice would be a key that validates and
        # never executes).
        if "inch_mm_alt" in rd:
            alt = rd["inch_mm_alt"]
            if rd.get("inches") is not True:
                _vthrow(f"list_spec.pricing.numbers['{nid}'].inch_mm_alt needs inches: true on the same reader.")
            if not _is_finite_number(alt) or isinstance(alt, bool) or alt <= 0 or float(alt) == 25.4:
                _vthrow(f"list_spec.pricing.numbers['{nid}'].inch_mm_alt must be a positive number other than 25.4.")
        if "typed_entry" in rd and rd["typed_entry"] not in _PRICING_TYPED_ENTRY:
            _vthrow(f"list_spec.pricing.numbers['{nid}'].typed_entry must be one of {sorted(_PRICING_TYPED_ENTRY)}, or be omitted.")
        # VP-1 (G7): a typed "DN 50" is 50 mm -- only on a one-size typed axis
        if "typed_dn" in rd and (rd["typed_dn"] is not True or rd.get("typed_entry") != "one_size"):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].typed_dn must be true, on a reader with typed_entry 'one_size'.")
        # SLICE 12e-4b (owner F-1): the per-axis nearest-size distance. A key on an axis that is not a ladder
        # would validate and never execute, so it is refused there (checked below, once `ladders` is known).
        if "near" in rd and (not _is_finite_number(rd["near"]) or isinstance(rd["near"], bool) or rd["near"] <= 0):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].near must be a positive number (the distance within which the nearest stocked size counts as the stated one).")
    choice_attrs = pr.get("choice_attrs")
    if not isinstance(choice_attrs, list) or not all(isinstance(c, str) and by_id.get(c, {}).get("type") == "choice" for c in choice_attrs):
        _vthrow("list_spec.pricing.choice_attrs must list choice item attribute definitions.")
    sku_attrs = set(numbers) | set(choice_attrs)
    if set(numbers) & set(choice_attrs):
        _vthrow("list_spec.pricing: an attribute cannot be both a number reader and a choice.")
    for key in ("ladders", "match_attrs"):
        lst = pr.get(key)
        if not isinstance(lst, list) or not all(isinstance(a, str) and a in sku_attrs for a in lst):
            _vthrow(f"list_spec.pricing.{key} must list SKU attributes (a numbers key or a choice_attrs entry).")
    for nid, rd in numbers.items():
        if isinstance(rd, dict) and "near" in rd and nid not in (pr.get("ladders") or []):
            _vthrow(f"list_spec.pricing.numbers['{nid}'].near needs '{nid}' in list_spec.pricing.ladders -- only a ladder matches a stated size to a stocked one.")
    # ---- SLICE 12c: the two resolution blocks ---------------------------------------------------
    # Placed AFTER the ladders, because both name a LADDER attribute and that is the namespace they
    # read from -- the rule that every name a step reads is checked where it reads it.
    sm = pr.get("size_match")
    if sm is not None:
        if not isinstance(sm, dict):
            _vthrow("list_spec.pricing.size_match must be an object.")
        unk = set(sm) - _PRICING_SIZE_MATCH_KEYS
        if unk:
            _vthrow(f"list_spec.pricing.size_match: unknown key(s): {', '.join(sorted(unk))}.")
        dps = sm.get("dp")
        if (not isinstance(dps, list) or not dps
                or not all(isinstance(d, int) and not isinstance(d, bool) and d >= 0 for d in dps)):
            _vthrow("list_spec.pricing.size_match.dp must be a non-empty list of rounding depths "
                    "(non-negative integers).")
        if len(set(dps)) != len(dps):
            _vthrow("list_spec.pricing.size_match.dp repeats a depth; each is tried once, in order.")
        # SLICE 12e-2 (owner Q14a / Q17): the two optional rungs of the ladder, each a closed shape.
        if "near" in sm:
            near = sm["near"]
            if not _is_finite_number(near) or isinstance(near, bool) or near <= 0:
                _vthrow("list_spec.pricing.size_match.near must be a positive number (the distance within which the nearest stocked size counts as the stated one).")
        if "below_smallest" in sm and sm["below_smallest"] not in _PRICING_BELOW_SMALLEST:
            _vthrow(f"list_spec.pricing.size_match.below_smallest must be one of {sorted(_PRICING_BELOW_SMALLEST)}, or be omitted.")
    cp = pr.get("compose")
    if cp is not None:
        if not isinstance(cp, dict):
            _vthrow("list_spec.pricing.compose must be an object.")
        unk = set(cp) - _PRICING_COMPOSE_KEYS
        if unk:
            _vthrow(f"list_spec.pricing.compose: unknown key(s): {', '.join(sorted(unk))}.")
        missing = _PRICING_COMPOSE_REQUIRED - set(cp)
        if missing:
            _vthrow(f"list_spec.pricing.compose needs {', '.join(sorted(missing))}.")
        # the axis that composes must be a LADDER: composition only has meaning above a top rung
        if cp["attr"] not in (pr.get("ladders") or []):
            _vthrow(f"list_spec.pricing.compose.attr '{cp['attr']}' is not one of the ladders; only a "
                    "laddered axis has a largest rung to compose above.")
        if not isinstance(cp["tolerance"], (int, float)) or isinstance(cp["tolerance"], bool) or cp["tolerance"] < 0:
            _vthrow("list_spec.pricing.compose.tolerance must be a non-negative number.")
        if (not isinstance(cp["max_layers"], int) or isinstance(cp["max_layers"], bool)
                or cp["max_layers"] < 2):
            # ⚠️ BY NAME, because one layer is what the ordinary ladder already is: a one-layer
            # "composition" is that ladder wearing the tolerance as a disguise, and it can shave a
            # stated value DOWN -- exactly the 26 -> 25 exception the owner refused.
            _vthrow("list_spec.pricing.compose.max_layers must be an integer of at least 2. One layer "
                    "is what the ladder already does; a composition is two or more.")
        ck = cp.get("cost_key")
        if ck is not None and (not isinstance(ck, str) or not ck.strip()):
            _vthrow("list_spec.pricing.compose.cost_key must be a non-empty rate key.")
        if "above_only" in cp and not isinstance(cp["above_only"], bool):
            _vthrow("list_spec.pricing.compose.above_only must be true or false.")
        oo = cp.get("outer_only")
        if oo is not None:
            if not isinstance(oo, dict) or set(oo) != _PRICING_OUTER_ONLY_KEYS:
                _vthrow("list_spec.pricing.compose.outer_only needs exactly attr and value.")
            if oo["attr"] not in choice_attrs:
                _vthrow(f"list_spec.pricing.compose.outer_only.attr '{oo['attr']}' is not a choice SKU "
                        "attribute of this category.")
            if oo["value"] not in (by_id[oo["attr"]].get("values") or []):
                _vthrow(f"list_spec.pricing.compose.outer_only.value '{oo['value']}' is not one of "
                        f"'{oo['attr']}'s values; the inner layers would take a value no SKU carries.")
        if "outer_surface" in cp:
            _validate_outer_surface(cp, pr, cfg, by_id, numbers, sku_attrs)
    # SLICE 12c: which SKU attribute labels a ladder rung. A row missing it is NOT A RUNG, so this is a
    # correctness key -- it must name an attribute the SKUs actually carry, or the ladder is empty and
    # every row refuses. Checked against the ITEM definitions, not `sku_attrs`: a label is not a
    # matching axis (ADP's `item_detail` is neither a `numbers` key nor a `choice_attrs` entry).
    la = pr.get("label_attr")
    if la is not None:
        if not isinstance(la, str) or not la.strip():
            _vthrow("list_spec.pricing.label_attr must be a non-empty string.")
        # VRF-4 (owner 2026-11-06 q4: capacity_label is no longer ASKED of the model): a label the SKUs carry may also be one
        # of the category's own top-level attribute definitions (the catalogue's columns) -- not every SKU column is a question
        top_ids = {d.get("id") for d in (cfg.get("attribute_definitions") or []) if isinstance(d, dict)}
        if la not in by_id and la not in top_ids and la != spec.get("family_attribute_id"):
            _vthrow(f"list_spec.pricing.label_attr '{la}' is not an item attribute of this category; "
                    "a ladder would skip every row and refuse everything.")
    # SLICE 12c FINISH (owner F4): the cladding values whose cost stays TYPED and editable. Every
    # other row shows the live computed figure, greyed. Must name values the category actually has.
    tc = pr.get("typed_cladding")
    if tc is not None:
        if not isinstance(tc, list) or not tc:
            _vthrow("list_spec.pricing.typed_cladding, when present, must be a non-empty list.")
        vocab = set()
        for a in choice_attrs:
            vocab |= set(by_id[a].get("values") or [])
        for v in tc:
            if v not in vocab:
                _vthrow(f"list_spec.pricing.typed_cladding names '{v}', which is not a value of any "
                        "choice attribute of this category.")
    nd = pr.get("number_defaults")
    if nd is not None:
        if not isinstance(nd, dict):
            _vthrow("list_spec.pricing.number_defaults must be an object.")
        for nid, spec_nd in nd.items():
            loc = f"list_spec.pricing.number_defaults['{nid}']"
            # the attribute must be a NUMBER this category reads -- a default for a number nothing
            # reads is the "validates but never executes" failure
            if nid not in numbers:
                _vthrow(f"{loc}: '{nid}' is not one of this category's numbers.")
            if not isinstance(spec_nd, dict):
                _vthrow(f"{loc} must be an object.")
            unk = set(spec_nd) - _PRICING_NUMBER_DEFAULT_KEYS
            if unk:
                _vthrow(f"{loc}: unknown key(s): {', '.join(sorted(unk))}.")
            v = spec_nd.get("value")
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                _vthrow(f"{loc}.value must be a number.")
            fams = spec_nd.get("families")
            if fams is not None:
                if not isinstance(fams, list) or not fams:
                    _vthrow(f"{loc}.families, when present, must be a non-empty list.")
                for f in fams:
                    if f not in (pr.get("families") or {}):
                        _vthrow(f"{loc}.families names '{f}', which is not a family of this category.")
            if not isinstance(spec_nd.get("rule"), str) or not spec_nd.get("rule").strip():
                _vthrow(f"{loc} needs a 'rule' saying whose ruling it is.")
            rbf = spec_nd.get("rule_by_family")
            if rbf is not None:
                # a family the default does not apply to would carry a line that is never said
                allowed = set(fams) if fams is not None else set(pr.get("families") or {})
                if not isinstance(rbf, dict) or not rbf or not all(
                        f in allowed and isinstance(t, str) and t.strip() for f, t in rbf.items()):
                    _vthrow(f"{loc}.rule_by_family must map families the default applies to, each to a line.")
    rn = pr.get("reason_names")
    if rn is not None and (not isinstance(rn, dict) or set(rn) - sku_attrs or not all(isinstance(v, str) and v for v in rn.values())):
        _vthrow("list_spec.pricing.reason_names must name SKU attributes only, each with a phrase.")
    # SLICE 6b: panel_controls -- OPTIONAL as a block (absent = today's controls), but when declared it must be COMPLETE
    # over every attribute the panel can show (the SKU attributes, the family attribute, a derive_when_none source)
    # and closed to that namespace, each with a known control. A missing attribute would fall back silently to a
    # code default, which is the "declared per attribute" rule (V5) failing without a sound.
    pc = pr.get("panel_controls")
    if pc is not None:
        if not isinstance(pc, dict):
            _vthrow("list_spec.pricing.panel_controls must be an object.")
        panel_ns = set(sku_attrs)
        fam_attr = spec.get("family_attribute_id")
        if isinstance(fam_attr, str) and fam_attr:
            panel_ns.add(fam_attr)
        for rule in pr.get("derive_when_none") or []:
            when = rule.get("when") if isinstance(rule, dict) else None
            if isinstance(when, dict) and isinstance(when.get("attr"), str):
                panel_ns.add(when["attr"])
        # VAV-2a2 (B3): the two typed boxes `band_from` shows in place of the band picker
        bfrom = pr.get("band_from")
        if isinstance(bfrom, dict):
            for k in ("airflow_attr", "inlet_attr"):
                if isinstance(bfrom.get(k), str):
                    panel_ns.add(bfrom[k])
        unknown_pc = set(pc) - panel_ns
        if unknown_pc:
            _vthrow(f"list_spec.pricing.panel_controls names attribute(s) the panel cannot show: {', '.join(sorted(unknown_pc))}.")
        bad_pc = sorted(k for k, v in pc.items() if v not in _PANEL_CONTROLS)
        if bad_pc:
            _vthrow(f"list_spec.pricing.panel_controls: each control must be one of {sorted(_PANEL_CONTROLS)} (bad: {', '.join(bad_pc)}).")
        missing_pc = panel_ns - set(pc)
        if missing_pc:
            _vthrow(f"list_spec.pricing.panel_controls must declare every attribute the panel can show; missing: {', '.join(sorted(missing_pc))}.")
        # OWNER FA8 (2026-10-04): "the attributes whic cannot be dropdowns and the user is expected to
        # type in, must have brief explantion abnout whathe user is expected to eneter there." A typed
        # field with no note is a box with no question, so the note is REQUIRED wherever typing is
        # possible -- and `panel_notes` is closed to the same namespace, for the same reason the
        # controls are: a note on an attribute the panel cannot show would never be read.
        notes = pr.get("panel_notes")
        # ⚠️ EVERY TYPED FIELD CARRIES A NOTE, owner ruling 2026-10-04 -- and the validator enforces it
        # "for every category that complies", which is the owner's own wording and the only reading
        # that works. A config DECLARING `panel_notes` must cover every typed field it has; one that
        # declares none is not refused.
        #
        # ⚠️ THAT SCOPE IS MEASURED, NOT CAUTIOUS. Requiring the map outright refused EVERY HISTORICAL
        # HVAC ASSET -- ADP has declared `text` controls with no notes since v9 -- and took 30 tests
        # with it, including the sweeps that pin "every asset file on disk validates with exactly
        # today's outcome". Those assets are frozen history; refusing them buys nothing and costs the
        # sweeps their meaning. The standard is held where it belongs instead: `test_an_07` pins that
        # EVERY typed field of EVERY category in the CURRENT asset has its note, so a new typed field
        # shipped without one fails loudly, while v9 stays as valid as it was the day it was minted.
        typed = {k for k, v in pc.items() if v in _TYPED_CONTROLS}
        if isinstance(notes, dict):
            unknown_n = set(notes) - panel_ns
            if unknown_n:
                _vthrow("list_spec.pricing.panel_notes names attribute(s) the panel cannot show: %s."
                        % ", ".join(sorted(unknown_n)))
            # SLICE 12c-S (owner S4 on F1, S5 on F16): a note may be a plain STRING, or a LIST OF
            # CLAUSES each optionally conditioned on what the pricing actually does for the block being
            # drawn. The ADP size note promised "plus depth where the BoQ gives one" on a family whose
            # pricing discards the depth; the Insulation thickness note promised automatic layering to a
            # family that stocks no sizes. The WORDING stays here in config; only the condition is code.
            bad_n = sorted(k for k, v in notes.items() if not _note_shape_ok(v))
            if bad_n:
                _vthrow("list_spec.pricing.panel_notes: each note must be a non-empty string, or a "
                        "non-empty list of {text, when_reads?, when_stocked?} clauses (bad: %s)."
                        % ", ".join(bad_n))
            # a clause condition naming an attribute must name a REAL SKU attribute, or it silently
            # never fires -- the "validates but never executes" failure this file exists to prevent
            for k, v in notes.items():
                if not isinstance(v, list):
                    continue
                for ci, c in enumerate(v):
                    ref = c.get("when_reads")
                    if ref is not None and ref not in sku_attrs:
                        _vthrow("list_spec.pricing.panel_notes['%s'][%d].when_reads: '%s' is not a SKU "
                                "attribute." % (k, ci, ref))
            # ⚠️ NO COVERAGE REQUIREMENT HERE, AND THAT IS A RULING, NOT A GAP (owner, final form
            # 2026-10-04). A note is required only where the field is TYPED **and** RENDERS on the
            # panel **and** is MANDATORY -- and two of those three are decided by the frontend's own
            # code paths (`itemFieldDefs` for rendering, the pricer itself for mandatory). Python
            # cannot read them, and re-deriving them here would be exactly the second list the owner
            # forbade -- free to drift from the panel, which is how a field loses its note silently.
            #
            # So this side checks SHAPE (a note names a real typed control, and says something), and
            # the three-condition rule is enforced where the code paths live:
            # `panelFieldAudit.missingNotes`, pinned by `itemListPricing.test.ts`.
            noted_not_typed = sorted(set(notes) - typed)
            if noted_not_typed:
                _vthrow("list_spec.pricing.panel_notes names field(s) that are not typed: %s. A note "
                        "on a dropdown would never be read." % ", ".join(noted_not_typed))
        elif notes is not None:
            _vthrow("list_spec.pricing.panel_notes must be an object.")
    # families: the family attribute's values, through the alias
    alias = pr.get("family_alias") or {}
    if not isinstance(alias, dict) or not all(isinstance(k, str) and isinstance(v, str) and k in family_vals and v in family_vals and k != v for k, v in alias.items()):
        _vthrow("list_spec.pricing.family_alias must map family values to other family values.")
    nsf = pr.get("no_sku_families") or []
    if not isinstance(nsf, list) or not all(isinstance(f, str) and f in family_vals for f in nsf):
        _vthrow("list_spec.pricing.no_sku_families must list family values.")
    fams = pr.get("families")
    if not isinstance(fams, dict) or not fams:
        _vthrow("list_spec.pricing.families must be a non-empty object.")
    for fname, f in fams.items():
        loc = f"list_spec.pricing.families['{fname}']"
        if fname not in family_vals or fname in alias or fname in nsf:
            _vthrow(f"{loc}: not a priceable family value (must be a family value that is neither an alias nor a no-SKU family).")
        if not isinstance(f, dict):
            _vthrow(f"{loc} must be an object.")
        unk = set(f) - _PRICING_FAMILY_KEYS
        if unk:
            _vthrow(f"{loc}: unknown key(s): {', '.join(sorted(unk))}.")
        needs = f.get("needs")
        if not isinstance(needs, list) or not all(isinstance(n, str) and n in sku_attrs for n in needs):
            _vthrow(f"{loc}.needs must list SKU attributes.")
        units = f.get("units")
        if not isinstance(units, dict) or not units:
            _vthrow(f"{loc}.units must be a non-empty object keyed by unit class.")
        for cls, u in units.items():
            uloc = f"{loc}.units['{cls}']"
            if cls not in ucls:
                _vthrow(f"{uloc}: '{cls}' is not a unit class.")
            if not isinstance(u, dict) or set(u) - _PRICING_UNIT_KEYS:
                _vthrow(f"{uloc} must be an object with needs / pipelines only.")
            if "needs" in u and (not isinstance(u["needs"], list) or not all(isinstance(n, str) and n in sku_attrs for n in u["needs"])):
                _vthrow(f"{uloc}.needs must list SKU attributes.")
            # SLICE 6 (owner T7): a block WITHOUT pipelines runs the config's own `pipelines` -- the shared per-item
            # default -- so the config must declare them (a non-empty `pipelines` is also what makes the list-mode
            # category eligible). A block WITH pipelines keeps its own (a conversion, a derived family).
            if "pipelines" in u:
                _validate_pricing_pipelines(u.get("pipelines"), uloc, pr, sku_attrs)
            elif not cfg.get("pipelines"):
                _vthrow(f"{uloc} declares no pipelines and the config's own pipelines are empty -- nothing would price this block.")
        conv = f.get("convert")
        if conv is not None:
            if not isinstance(conv, dict):
                _vthrow(f"{loc}.convert must be an object keyed by the ROW's unit class.")
            for cls, opts in conv.items():
                cloc = f"{loc}.convert['{cls}']"
                if cls not in ucls:
                    _vthrow(f"{cloc}: '{cls}' is not a unit class.")
                if cls in units:
                    _vthrow(f"{cloc}: the family already prices per {cls}; a conversion from it is unreachable.")
                if not isinstance(opts, list) or not opts:
                    _vthrow(f"{cloc} must be a non-empty list of options.")
                for oi, o in enumerate(opts):
                    oloc = f"{cloc}[{oi}]"
                    if not isinstance(o, dict) or set(o) - _PRICING_CONVERT_KEYS:
                        _vthrow(f"{oloc} must be an object with to / needs / rule / pipelines (and show_numbers / name_missing) only.")
                    if o.get("to") not in units:
                        _vthrow(f"{oloc}.to must name a unit class the family prices.")
                    # DU-1 (owner Q4 2026-11-15 15:46-15:50 + NOTE 3: "any direct conversions like sqm to sqft"): an option declaring
                    # `direct: true` is a DIRECT unit conversion that reads no fact -- its needs are exactly empty; every other option
                    # still names the SKU attributes it reads
                    if "direct" in o:
                        if o["direct"] is not True:
                            _vthrow(f"{oloc}.direct must be exactly true, or be omitted.")
                        if o.get("needs") != []:
                            _vthrow(f"{oloc}: a direct conversion reads no fact -- its needs must be an empty list.")
                    elif not isinstance(o.get("needs"), list) or not o["needs"] or not all(isinstance(n, str) and n in sku_attrs for n in o["needs"]):
                        _vthrow(f"{oloc}.needs must be a non-empty list of SKU attributes.")
                    if not isinstance(o.get("rule"), str) or not o["rule"]:
                        _vthrow(f"{oloc}.rule must be a non-empty string.")
                    for bkey in ("show_numbers", "name_missing"):
                        if bkey in o and o[bkey] is not True:
                            _vthrow(f"{oloc}.{bkey} must be exactly true, or be omitted.")
                    _validate_pricing_pipelines(o.get("pipelines"), oloc, pr, sku_attrs)
        # SLICE 12c-S (owner S10): every hidden class must be one the family could otherwise be offered
        # in, and a family may not hide ALL of them -- a picker with nothing in it cannot be used.
        uno = f.get("units_not_offered")
        if uno is not None:
            offerable = set(units) | set(conv or {})
            if not isinstance(uno, list) or not uno or not all(isinstance(c, str) for c in uno):
                _vthrow(f"{loc}.units_not_offered must be a non-empty list of unit classes.")
            unknown_u = [c for c in uno if c not in offerable]
            if unknown_u:
                _vthrow(f"{loc}.units_not_offered names unit class(es) the family is not offered in anyway: "
                        f"{', '.join(sorted(unknown_u))}.")
            if not offerable - set(uno):
                _vthrow(f"{loc}.units_not_offered hides every unit class the family can be priced in.")
    # SLICE 6 (T7): the config-level pipelines of a list-mode config ARE per-item pipelines (the shared default), so
    # they pass the item-list shape checks as well as the generic pipeline checks
    if cfg.get("pipelines"):
        _validate_pricing_pipelines(cfg.get("pipelines"), "list_spec.pricing (the config's own pipelines)", pr, sku_attrs)
    # SLICE 12d-1a (owner R2): `family_when_none` -- the family a row with NO material answer prices
    # as. Every name is checked in the namespace it reads from: a unit class is a `unit_classes`
    # key, a family is a PRICEABLE family (neither an alias nor a no-SKU family), a word is a
    # non-empty string. PRESENCE is tested before any `or` idiom: an empty object is a mistake,
    # never an inert key (the `override_when: {}` lesson).
    if "family_when_none" in pr:
        _validate_family_when_none(pr["family_when_none"], ucls, fams)
    # SLICE 12d-1a (owner R4): `value_map` -- presence before the `or []` idiom, as above.
    if "value_map" in pr:
        _validate_value_map(pr["value_map"], by_id, choice_attrs, fams)
    # SLICE 12d-4a (owner D3 / D7 / D9b / D8): the four audit-fix keys, each PRESENCE-tested and shape-checked
    # (an empty list / object is a mistake, never an inert key).
    if "named_in_row" in pr:
        _validate_named_in_row(pr["named_in_row"], by_id, choice_attrs)
    # ADP-5a (SCOPE-5a-1): `family_merge` -- PRESENCE before any `or` idiom, as every key above
    if "family_merge" in pr:
        _validate_family_merge(pr["family_merge"], fams, numbers)
    # VRF-3a: `split` -- PRESENCE, as every key above
    if "split" in pr:
        _validate_split(pr["split"], pr, fams)
    # VRF-3a K2: `per_set` / `lot_units` -- PRESENCE, as every key above
    if "per_set" in pr:
        _validate_per_set(pr["per_set"], pr, fams)
    if "lot_units" in pr:
        _validate_lot_units(pr["lot_units"], pr)
    # VP-1 (N1 / N2 / N5): the three keys, PRESENCE-tested like every key above
    if "scope" in pr:
        if "extras" in pr:
            _vthrow("list_spec.pricing.scope: a category with extras keeps its scope in extras.scope (one scope per category).")
        _validate_scope(pr["scope"], "list_spec.pricing.scope")
        ma = pr["scope"].get("model_attr")
        if ma is not None and (not isinstance(ma, str) or ma not in by_id or by_id[ma].get("type") != "choice"):
            _vthrow("list_spec.pricing.scope.model_attr must name a choice question of list_spec.attribute_definitions.")
        if ma is not None and not set(pr["scope"]["options"][:3]) <= set(by_id[ma].get("values") or []):
            _vthrow("list_spec.pricing.scope.model_attr's question must offer the scope's first three options.")
    if "blank_unit_refuses" in pr and pr["blank_unit_refuses"] is not True:
        _vthrow("list_spec.pricing.blank_unit_refuses must be true, or be omitted.")
    if "blank_unit_bar" in pr:
        bb = pr["blank_unit_bar"]
        if not isinstance(bb, dict) or set(bb) != {"title", "line"} or not all(_nonempty_str(bb[k]) for k in bb):
            _vthrow("list_spec.pricing.blank_unit_bar needs exactly title and line (non-empty strings).")
        if pr.get("blank_unit_refuses") is True:
            _vthrow("list_spec.pricing.blank_unit_bar shows on a priced no-unit row: it cannot sit beside blank_unit_refuses.")
    if "chain_values" in pr:
        _validate_chain_values(pr["chain_values"], spec, by_id, "list_spec.pricing.chain_values")
    if "sheet_heading_notes" in pr:
        _validate_sheet_heading_notes(pr["sheet_heading_notes"], "list_spec.pricing.sheet_heading_notes")
    # VRF-3b: `extras` -- PRESENCE, as every key above
    if "extras" in pr:
        _validate_extras(pr["extras"], pr, fams)
    # VRF-4: `working_standby` -- PRESENCE, as every key above; then every answer the pricer reads is a declared question
    if "working_standby" in pr:
        _validate_working_standby(pr["working_standby"], "list_spec.pricing.working_standby")
    _validate_vrf4_reads(None, pr, by_id)
    if "unstocked_materials" in pr:
        _validate_unstocked_materials(pr["unstocked_materials"], by_id, sku_attrs, numbers)
    if "refuse_on_unit_class" in pr:
        _validate_refuse_on_unit_class(pr["refuse_on_unit_class"], by_id, choice_attrs, ucls, fams)
    if "existing_work" in pr:
        _validate_existing_work(pr["existing_work"])
    if "read_notes" in pr:
        _validate_read_notes(pr["read_notes"], by_id, fams, sku_attrs, numbers)
    # ADP-5d (owner R6b / R9 / R13 / R4): the three new keys, PRESENCE-tested like every key above
    if "stream_heading_default" in pr:
        _validate_stream_heading_default(pr["stream_heading_default"], by_id, choice_attrs, fams, pr.get("defaults"))
    if "text_notes" in pr:
        _validate_text_notes(pr["text_notes"], by_id, fams, ucls)
    # DU-1 (FIX-3 / reasons): display-only Derivation keys, PRESENCE-tested like every key above
    if "rule_lines" in pr:
        _validate_rule_lines(pr["rule_lines"])
    if "derivation_reasons" in pr:
        _validate_derivation_reasons(pr["derivation_reasons"])
    # DU-1 PART B: the Ducting keys, PRESENCE-tested like every key above
    if "family_alias_offered" in pr:
        fao = pr["family_alias_offered"]
        alias_map = pr.get("family_alias") or {}
        if not isinstance(fao, list) or not fao or not all(isinstance(a, str) and a in alias_map for a in fao) or len(set(fao)) != len(fao):
            _vthrow("list_spec.pricing.family_alias_offered must list family_alias keys (each once).")
    if "no_sku_refusals" in pr:
        nsr = pr["no_sku_refusals"]
        if not pr.get("no_sku_families"):
            _vthrow("list_spec.pricing.no_sku_refusals needs no_sku_families (a refusal of a no-SKU item).")
        if not isinstance(nsr, list) or not nsr:
            _vthrow("list_spec.pricing.no_sku_refusals must be a non-empty list.")
        for i, r in enumerate(nsr):
            rloc = f"list_spec.pricing.no_sku_refusals[{i}]"
            if not isinstance(r, dict) or set(r) != {"words", "refuse"}:
                _vthrow(f"{rloc} needs exactly words and refuse.")
            if not isinstance(r["words"], list) or not r["words"] or not all(_nonempty_str(w) for w in r["words"]):
                _vthrow(f"{rloc}.words must be a non-empty list of words.")
            _strings_ok(r, rloc, ("refuse",))
    if "family_alias_needs" in pr:
        fan = pr["family_alias_needs"]
        alias_map = pr.get("family_alias") or {}
        known = set(pr.get("numbers") or {}) | set(pr.get("match_attrs") or []) | set(pr.get("choice_attrs") or [])
        if not isinstance(fan, dict) or not fan:
            _vthrow("list_spec.pricing.family_alias_needs must be a non-empty object.")
        for a, needs in fan.items():
            if a not in alias_map:
                _vthrow(f"list_spec.pricing.family_alias_needs: '{a}' is not a family_alias key.")
            if not isinstance(needs, list) or not needs or not all(isinstance(n, str) and n in known for n in needs) or len(set(needs)) != len(needs):
                _vthrow(f"list_spec.pricing.family_alias_needs['{a}'] must list this config's priced attributes (each once).")
    if "no_sku_refuse_default" in pr:
        if not pr.get("no_sku_refusals"):
            _vthrow("list_spec.pricing.no_sku_refuse_default needs no_sku_refusals (the default after its entries).")
        _strings_ok(pr, "list_spec.pricing", ("no_sku_refuse_default",))
    if "paint_row" in pr:
        _validate_paint_row(pr["paint_row"], spec)
    if "combination_warning" in pr:
        _validate_combination_warning(pr["combination_warning"], pr)
    if "own_row_check" in pr:
        _validate_own_row_check(pr["own_row_check"], spec)
    if "integrator_cabling" in pr:
        _validate_integrator_cabling(pr["integrator_cabling"], pr)
        _validate_cabling_zero_rows(pr["integrator_cabling"])
    if "existing_boxes" in pr:
        _validate_existing_boxes(pr["existing_boxes"], pr)
    if "band_from" in pr:
        _validate_band_from(pr["band_from"], spec)
    if "sheet_shares" in pr:
        _validate_sheet_shares(pr["sheet_shares"], spec)
    if "withdrawn_families" in pr:
        _validate_withdrawn_families(pr["withdrawn_families"], spec)
    if "user_addable" in pr:
        _validate_user_addable(pr["user_addable"], spec)
    if "claims_filed" in pr:
        _validate_claims_filed(pr["claims_filed"], spec, cfg.get("category_id"))
    if "add_group" in pr:
        _validate_add_group(pr["add_group"], spec)
    if "family_units_label" in pr:
        _validate_family_units_label(pr["family_units_label"], spec)
    if "source_tags" in pr:
        _validate_source_tags(pr["source_tags"], spec)
    if "two_insulations" in pr:
        ti = pr["two_insulations"]
        tloc = "list_spec.pricing.two_insulations"
        if not isinstance(ti, dict) or set(ti) != {"section", "keep_words", "second_words", "line"}:
            _vthrow(f"{tloc} must carry exactly section / keep_words / second_words / line.")
        if ti["section"] not in [s.get("id") for s in (spec.get("sections") or []) if isinstance(s, dict)]:
            _vthrow(f"{tloc}.section must name a section of this config.")
        for k in ("keep_words", "second_words"):
            try:
                re.compile(ti[k])
            except (re.error, TypeError):
                _vthrow(f"{tloc}.{k} must be a regular expression.")
        _sentence(ti, "line", tloc, ("{t}",))
    if "row_refusals" in pr:
        rr = pr["row_refusals"]
        if not isinstance(rr, list) or not rr:
            _vthrow("list_spec.pricing.row_refusals must be a non-empty list.")
        for i, r in enumerate(rr):
            rloc = f"list_spec.pricing.row_refusals[{i}]"
            # DU-3 (W4): an optional `rule_line` -- the Derivation line's title
            if not isinstance(r, dict) or not ({"pattern", "line"} <= set(r) <= {"pattern", "line", "rule_line"}):
                _vthrow(f"{rloc} must carry exactly pattern / line (and optionally rule_line).")
            try:
                re.compile(r["pattern"])
            except (re.error, TypeError):
                _vthrow(f"{rloc}.pattern must be a regular expression.")
            _sentence(r, "line", rloc)
    if "partial_insulation" in pr:
        pi = pr["partial_insulation"]
        ploc = "list_spec.pricing.partial_insulation"
        if not isinstance(pi, dict) or set(pi) != {"pattern", "line"}:
            _vthrow(f"{ploc} must carry exactly pattern / line.")
        try:
            # the panel reads it as a JavaScript pattern: its named groups (?<name>...) are Python's (?P<name>...)
            pat = re.compile(re.sub(r"\(\?<(?![=!])", "(?P<", pi["pattern"]))
        except (re.error, TypeError):
            _vthrow(f"{ploc}.pattern must be a regular expression.")
        if not {"kind", "span"} <= set(pat.groupindex):
            _vthrow(f"{ploc}.pattern must name the groups kind and span.")
        _sentence(pi, "line", ploc, ("{kind}", "{span}"))
    if "sheet_insulation" in pr:
        _validate_sheet_insulation(pr["sheet_insulation"], spec)
    for nk, nd in (pr.get("numbers") or {}).items():
        if isinstance(nd, dict) and "gauge" in nd:
            _validate_gauge(nd["gauge"], f"list_spec.pricing.numbers['{nk}'].gauge", pr, by_id)
    if "companion_items" in pr:
        _validate_companion_items(pr["companion_items"], by_id, fams, ucls, spec.get("family_attribute_id") or "family")
    # SLICE 12d-1a (owner R7): `panel_readonly` -- each a `text` item definition that NO pricing rule
    # reads (not a SKU attribute, not a `numbers` source): recorded and shown, never matched.
    # SLICE 12d-1b (owner T5): `no_sku_named_by` -- ONE `text` item definition the pricing does not read.
    if "no_sku_named_by" in pr:
        nb = pr["no_sku_named_by"]
        if not isinstance(nb, str) or not nb.strip():
            _vthrow("list_spec.pricing.no_sku_named_by must be an item attribute id.")
        read_by_pricing_nb = set(sku_attrs) | {src for n in numbers.values() for src in (n.get("from") or [])}
        if spec.get("family_attribute_id"):
            read_by_pricing_nb.add(spec["family_attribute_id"])
        if nb not in by_id:
            _vthrow(f"list_spec.pricing.no_sku_named_by names '{nb}', which is not an item attribute of this category.")
        if nb in read_by_pricing_nb:
            _vthrow(f"list_spec.pricing.no_sku_named_by: '{nb}' is read by the pricing and cannot name a material.")
        if by_id[nb].get("type") != "text":
            _vthrow(f"list_spec.pricing.no_sku_named_by: '{nb}' must be a text definition.")
    if "panel_readonly" in pr:
        ro = pr["panel_readonly"]
        if not isinstance(ro, list) or not ro or not all(isinstance(x, str) and x.strip() for x in ro):
            _vthrow("list_spec.pricing.panel_readonly must be a non-empty list of item attribute ids.")
        read_by_pricing = set(sku_attrs) | {src for n in numbers.values() for src in (n.get("from") or [])}
        if spec.get("family_attribute_id"):
            read_by_pricing.add(spec["family_attribute_id"])
        for x in ro:
            if x not in by_id:
                _vthrow(f"list_spec.pricing.panel_readonly names '{x}', which is not an item attribute of this category.")
            if x in read_by_pricing:
                _vthrow(f"list_spec.pricing.panel_readonly: '{x}' is read by the pricing and cannot be read-only.")
            if by_id[x].get("type") != "text":
                _vthrow(f"list_spec.pricing.panel_readonly: '{x}' must be a text definition.")
    # SLICE 12e-2 (owner Q10): `panel_optional` -- text definitions the panel shows as an OPTIONAL typed box and
    # NO pricing rule reads (the `panel_readonly` namespace, with a box). An attribute is one or the other.
    if "panel_optional" in pr:
        po = pr["panel_optional"]
        if not isinstance(po, list) or not po or not all(isinstance(x, str) and x.strip() for x in po):
            _vthrow("list_spec.pricing.panel_optional must be a non-empty list of item attribute ids.")
        read_by_pricing_po = set(sku_attrs) | {src for n in numbers.values() for src in (n.get("from") or [])}
        if spec.get("family_attribute_id"):
            read_by_pricing_po.add(spec["family_attribute_id"])
        for x in po:
            if x not in by_id:
                _vthrow(f"list_spec.pricing.panel_optional names '{x}', which is not an item attribute of this category.")
            if x in read_by_pricing_po:
                _vthrow(f"list_spec.pricing.panel_optional: '{x}' is read by the pricing and cannot be an optional box.")
            if by_id[x].get("type") != "text":
                _vthrow(f"list_spec.pricing.panel_optional: '{x}' must be a text definition.")
            if x in (pr.get("panel_readonly") or []):
                _vthrow(f"list_spec.pricing.panel_optional: '{x}' is also panel_readonly -- an attribute is one or the other.")
    # SLICE 12e-2 (owner Q19 / C2): `unit_refusal` -- the sentence for a unit outside the category's classes.
    if "unit_refusal" in pr:
        ur = pr["unit_refusal"]
        if not isinstance(ur, str) or not ur.strip() or "{unit}" not in ur:
            _vthrow("list_spec.pricing.unit_refusal must be a sentence carrying {unit} (the unit as the row wrote it).")
    # SLICE 12e-2 (owner Q16 / Q15 / Q18): `family_text` -- PRESENCE before any `or` idiom, as every list key.
    if "family_text" in pr:
        read_by_pricing_ft = set(sku_attrs) | {src for n in numbers.values() for src in (n.get("from") or [])}
        if spec.get("family_attribute_id"):
            read_by_pricing_ft.add(spec["family_attribute_id"])
        _validate_family_text(pr["family_text"], family_vals, fams, by_id, read_by_pricing_ft)
    # SLICE 12e-5b (owner R2 / R5): `choice_text`, `material_text` -- PRESENCE before any `or` idiom.
    if "choice_text" in pr:
        _validate_choice_text(pr["choice_text"], by_id, choice_attrs, _read_by_pricing(spec, sku_attrs, numbers))
    if "material_text" in pr:
        global _NUMBERS_OF_CURRENT
        _NUMBERS_OF_CURRENT = numbers
        try:
            _validate_material_text(pr["material_text"], by_id, family_vals, fams, ucls, _read_by_pricing(spec, sku_attrs, numbers))
        finally:
            _NUMBERS_OF_CURRENT = None
    # defaults: applied only over a "None" answer, so only an allow_none choice may carry one
    dfl = pr.get("defaults") or {}
    if not isinstance(dfl, dict):
        _vthrow("list_spec.pricing.defaults must be an object.")
    for attr, d in dfl.items():
        dloc = f"list_spec.pricing.defaults['{attr}']"
        if attr not in choice_attrs or not by_id[attr].get("allow_none"):
            _vthrow(f"{dloc}: only an allow_none choice attribute may carry a default.")
        if not isinstance(d, dict) or set(d) - _PRICING_DEFAULT_KEYS or not isinstance(d.get("rule"), str) or not d["rule"]:
            _vthrow(f"{dloc} must be an object with rule and value / by_family.")
        if "note" in d and not _nonempty_str(d["note"]):
            _vthrow(f"{dloc}.note must be a non-empty sentence.")
        vals = by_id[attr]["values"]
        if ("value" in d) == ("by_family" in d):
            _vthrow(f"{dloc} must carry exactly one of value / by_family.")
        if "absent_as_none" in d and not isinstance(d["absent_as_none"], bool):
            _vthrow(f"{dloc}.absent_as_none must be true or false.")
        if "boq_rows_only" in d and (not isinstance(d["boq_rows_only"], bool) or (d["boq_rows_only"] and d.get("absent_as_none") is not True)):
            _vthrow(f"{dloc}.boq_rows_only must be true or false, and true only beside absent_as_none: true.")
        if "unlisted" in d:
            ul = d["unlisted"]
            if "value" not in d:
                _vthrow(f"{dloc}.unlisted needs a single value to price as (not by_family).")
            if not isinstance(ul, dict) or not ({"several", "off_sheet"} <= set(ul) <= {"several", "off_sheet", "from_attr", "several_rule"}) or not all(
                    isinstance(ul.get(k), str) and "{said}" in ul[k] for k in ("several", "off_sheet")) or (
                    "from_attr" in ul and not _nonempty_str(ul["from_attr"])):
                _vthrow(f"{dloc}.unlisted must be {{several, off_sheet}}, each a line carrying {{said}} (the row's words).")
            if "several_rule" in ul:
                sr = ul["several_rule"]
                if not isinstance(sr, dict) or set(sr) != {"one_of", "first_stocked", "none_stocked"} or not all(
                        isinstance(sr[k], str) and "{said}" in sr[k] for k in sr) or "{make}" not in sr["first_stocked"]:
                    _vthrow(f"{dloc}.unlisted.several_rule needs exactly one_of, first_stocked (naming {{make}}) and none_stocked, each naming {{said}}.")
        if "below_smallest" in d:
            bs = d["below_smallest"]
            if not isinstance(bs, dict) or set(bs) != {"size_attr", "then", "rule"} or bs.get("then") not in vals or not _nonempty_str(bs.get("rule")) \
                    or "{n}" not in bs["rule"] or bs.get("size_attr") not in (pr.get("numbers") or {}):
                _vthrow(f"{dloc}.below_smallest needs exactly size_attr (a number reader), then (one of the values) and rule (naming {{n}}).")
        if "value" in d and d["value"] not in vals:
            _vthrow(f"{dloc}.value must be one of the attribute's values.")
        if "by_family" in d and (not isinstance(d["by_family"], dict) or not d["by_family"] or not all(
                k in fams and v in vals for k, v in d["by_family"].items())):
            _vthrow(f"{dloc}.by_family must map priceable families to the attribute's values.")
        if "rule_by_family" in d and ("by_family" not in d or not isinstance(d["rule_by_family"], dict) or not d["rule_by_family"] or not all(
                k in d["by_family"] and isinstance(v, str) and v.strip() for k, v in d["rule_by_family"].items())):
            _vthrow(f"{dloc}.rule_by_family must map families of by_family to a non-empty line.")
    dwn = pr.get("derive_when_none") or []
    if not isinstance(dwn, list):
        _vthrow("list_spec.pricing.derive_when_none must be a list.")
    for i, r in enumerate(dwn):
        rloc = f"list_spec.pricing.derive_when_none[{i}]"
        if not isinstance(r, dict) or set(r) - _PRICING_DERIVE_KEYS or set(_PRICING_DERIVE_KEYS) - set(r):
            _vthrow(f"{rloc} must carry attr / families / when / then / rule.")
        if r["attr"] not in choice_attrs or not by_id[r["attr"]].get("allow_none"):
            _vthrow(f"{rloc}.attr must be an allow_none choice attribute.")
        if r["then"] not in by_id[r["attr"]]["values"]:
            _vthrow(f"{rloc}.then must be one of the attribute's values.")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must list priceable families.")
        w = r["when"]
        if not isinstance(w, dict) or set(w) != {"attr", "equals"} or w["attr"] not in by_id or by_id[w["attr"]].get("type") != "choice" or w["equals"] not in by_id[w["attr"]]["values"]:
            _vthrow(f"{rloc}.when must be {{attr: a choice attribute, equals: one of its values}}.")
        if not isinstance(r["rule"], str) or not r["rule"]:
            _vthrow(f"{rloc}.rule must be a non-empty string.")
    # SLICE 8 (owner M-b): the overrides. Every name is checked in the namespace it reads from, exactly as
    # `derive_when_none` is: the target and the condition are both CHOICE attributes of this category, the
    # values are from their own vocabularies, and the families are priceable ones. The one deliberate
    # difference from `derive_when_none` is that the TARGET need not be allow_none -- an override replaces a
    # value the row DID state, so "the row may leave it unsaid" is not a precondition of it.
    # the presence test comes BEFORE the `or []` idiom on purpose: an EMPTY dict is falsy, so `or []` would
    # swallow `"override_when": {}` and ship a silently inert key -- the exact failure the closed allowlists exist
    # to prevent. Absent is still absent, and still fine.
    if "override_when" in pr and not isinstance(pr["override_when"], list):
        _vthrow("list_spec.pricing.override_when must be a list.")
    ovr = pr.get("override_when") or []
    for i, r in enumerate(ovr):
        rloc = f"list_spec.pricing.override_when[{i}]"
        if not isinstance(r, dict) or set(r) - _PRICING_OVERRIDE_KEYS or _PRICING_OVERRIDE_REQUIRED - set(r):
            _vthrow(f"{rloc} must carry attr / families / when / then / rule.")
        if "display" in r and (not isinstance(r["display"], str) or not r["display"].strip()):
            _vthrow(f"{rloc}.display must be a non-empty string.")
        if r["attr"] not in choice_attrs:
            _vthrow(f"{rloc}.attr must be a choice attribute.")
        if r["then"] not in by_id[r["attr"]]["values"]:
            _vthrow(f"{rloc}.then must be one of the attribute's values.")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must list priceable families.")
        w = r["when"]
        if not isinstance(w, dict) or set(w) != {"attr", "equals"} or w["attr"] not in choice_attrs or w["equals"] not in by_id[w["attr"]]["values"]:
            _vthrow(f"{rloc}.when must be {{attr: a choice attribute, equals: one of its values}}.")
        if w["attr"] == r["attr"]:
            _vthrow(f"{rloc}: an override cannot be conditioned on the attribute it sets.")
        if not isinstance(r["rule"], str) or not r["rule"]:
            _vthrow(f"{rloc}.rule must be a non-empty string.")
    # SLICE 9 (owner A-4): the SECOND KEYS. `primary` and every `key` entry are SKU attributes of this category,
    # so a typo cannot ship a rule that reads an attribute nothing carries. `alt_key` is deliberately NOT checked
    # against that namespace: it names attributes the CATALOGUE carries (the spec reader's alternative wording),
    # which no config declares -- it is checked for shape and for not colliding with the key itself.
    # Presence before the `or []` idiom, for the reason recorded above `override_when`.
    if "second_key" in pr and not isinstance(pr["second_key"], list):
        _vthrow("list_spec.pricing.second_key must be a list.")
    for i, r in enumerate(pr.get("second_key") or []):
        rloc = f"list_spec.pricing.second_key[{i}]"
        if not isinstance(r, dict) or set(r) - _PRICING_SECOND_KEY_KEYS or {"families", "primary", "key", "name", "primary_pick"} - set(r):
            _vthrow(f"{rloc} must carry families / primary / key / name / primary_pick (alt_key optional).")
        if not isinstance(r["families"], list) or not r["families"] or not all(f in fams for f in r["families"]):
            _vthrow(f"{rloc}.families must list priceable families.")
        if r["primary"] not in sku_attrs:
            _vthrow(f"{rloc}.primary must be a SKU attribute.")
        if not isinstance(r["key"], list) or not r["key"] or not all(isinstance(k, str) and k in sku_attrs for k in r["key"]):
            _vthrow(f"{rloc}.key must be a non-empty list of SKU attributes.")
        if r["primary"] in r["key"]:
            _vthrow(f"{rloc}.key cannot contain the primary key.")
        if "alt_key" in r:
            ak = r["alt_key"]
            if not isinstance(ak, list) or len(ak) != len(r["key"]) or not all(isinstance(k, str) and k.strip() for k in ak):
                _vthrow(f"{rloc}.alt_key must list one catalogue attribute per key entry.")
            if set(ak) & set(r["key"]):
                _vthrow(f"{rloc}.alt_key cannot name a key attribute.")
        if not isinstance(r["name"], str) or not r["name"]:
            _vthrow(f"{rloc}.name must be a non-empty string.")
        if r["primary_pick"] not in _PRICING_PRIMARY_PICKS:
            _vthrow(f"{rloc}.primary_pick must be one of {sorted(_PRICING_PRIMARY_PICKS)}.")


def _validate_pricing_pipelines(pipelines, loc, pr, sku_attrs):
    """The pipelines an item-list unit block / conversion option declares: existing steps only, with the shape
    checks the config-level pipelines get; every `_from_attr` names a SKU attribute; a component_ref's ref
    names the pricing kind and, beyond kind / qty, only SKU attributes or the projected unit-class key."""
    if not isinstance(pipelines, dict) or not pipelines:
        _vthrow(f"{loc}.pipelines must be a non-empty object.")
    readable = set(sku_attrs) | {pr["unit_class_attr"], "family"}
    for pid, p in pipelines.items():
        ploc = f"{loc}.pipelines['{pid}']"
        if not isinstance(p, dict):
            _vthrow(f"{ploc} must be an object.")
        if not isinstance(p.get("output"), list) or not p["output"] or not all(isinstance(o, str) and o for o in p["output"]):
            _vthrow(f"{ploc}: output must be a non-empty list of strings.")
        steps = p.get("steps")
        if not isinstance(steps, list) or not steps:
            _vthrow(f"{ploc}: steps must be a non-empty list.")
        for si, s in enumerate(steps):
            where = f"{ploc} step {si}"
            if not isinstance(s, dict):
                _vthrow(f"{where}: must be an object.")
            st = s.get("step")
            if st not in _PRICING_STEP_TYPES:
                _vthrow(f"{where}: step '{st}' is not one of the item-list pricing steps ({', '.join(sorted(_PRICING_STEP_TYPES))}).")
            if st == "match_master_row":
                params = s.get("params")
                # VRF-2b (Q2): ... or one of its `extra_kinds` (a Misc family's own kind); nothing else
                if not isinstance(params, dict) or params.get("kind") not in _pricing_kinds(pr):
                    _vthrow(f"{where}: match_master_row must match the pricing kind '{pr['kind']}'"
                            + (f" or one of its extra_kinds ({', '.join(pr['extra_kinds'])})" if pr.get("extra_kinds") else "") + ".")
            elif st == "scale":
                for key in ("target", "result", "formula"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: scale needs a string '{key}'.")
                _validate_params(s.get("params"), where)
                for pk, pv in (s.get("params") or {}).items():
                    if pk.endswith(_FROM_ATTR_SUFFIX) and pv not in sku_attrs:
                        _vthrow(f"{where}: '{pk}' names '{pv}', which is not a SKU attribute.")
            elif st == "roundup":
                if not isinstance(s.get("target"), str) or not s.get("target"):
                    _vthrow(f"{where}: roundup needs a string 'target'.")
                params = s.get("params")
                if not isinstance(params, dict) or not _is_finite_number(params.get("digits")):
                    _vthrow(f"{where}: roundup needs params.digits (a finite number).")
                # DU-1 (owner QR-1 (c)): `mode: "half_up"` = Excel ROUND; absent = ROUNDUP
                if "mode" in params and params["mode"] != "half_up":
                    _vthrow(f"{where}: roundup params.mode may only be 'half_up'.")
            elif st == "sum_components":
                if not isinstance(s.get("result"), str) or not s.get("result"):
                    _vthrow(f"{where}: sum_components needs a string 'result'.")
            elif st == "rate_ref":
                # SLICE 12c -- mirrors the config-level branch exactly, so a pipeline that validates on
                # one path cannot be refused on the other. `result` is the ctx key a later step reads.
                ref = s.get("ref")
                if not isinstance(ref, dict) or not isinstance(ref.get("kind"), str) or not ref.get("kind"):
                    _vthrow(f"{where}: rate_ref needs ref.kind (a string).")
                for key in ("target", "result"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: rate_ref needs a string '{key}'.")
                for bad in _RATE_REF_FORBIDDEN:
                    if bad in s:
                        _vthrow(
                            f"{where}: rate_ref must not carry '{bad}'. A pricing input is a single "
                            "number, not a component: read it with rate_ref and use it in a later step."
                        )
                # ⚠️ A ref value here may name a SKU attribute ("@thickness_mm") or be a literal. It is
                # NOT checked against `sku_attrs`, because a pricing input is resolved in the INPUT
                # kind's own namespace (`item`, `name`), which is not this category's attribute set.
                # The interpreter refuses an unresolved bind loudly at price time, naming it.
            elif st == "component":
                # SLICE 12c -- `target` OPTIONAL (the interpreter has always treated it so: a component
                # whose formula is param-only reads no price off the matched row -- which is exactly
                # Insulation's cladding). Present-but-blank stays an error, so a typo is still caught.
                for key in ("name", "formula"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: component needs a string '{key}'.")
                if "target" in s and (not isinstance(s.get("target"), str) or not s.get("target")):
                    _vthrow(f"{where}: component 'target', when present, must be a non-empty string.")
                _validate_params(s.get("params"), where)
                conds = s.get("conditions")
                if conds is not None:
                    if not isinstance(conds, list) or not conds:
                        _vthrow(f"{where}: component 'conditions', when present, must be a non-empty list.")
                    for ci, c in enumerate(conds):
                        if not isinstance(c, dict) or not isinstance(c.get("when"), dict) or not c["when"]:
                            _vthrow(f"{where} condition {ci}: needs a non-empty 'when' object.")
                        # every key a condition branches on is a fact of THIS category
                        for wk in c["when"]:
                            if wk not in sku_attrs and wk != pr["unit_class_attr"] and wk != "family":
                                _vthrow(f"{where} condition {ci}: 'when' names '{wk}', which is not a "
                                        f"SKU attribute of this category.")
                        _validate_params(c.get("params"), f"{where} condition {ci}")
                        for pk, pv in (c.get("params") or {}).items():
                            if pk.endswith(_FROM_ATTR_SUFFIX) and pv not in sku_attrs:
                                _vthrow(f"{where} condition {ci}: '{pk}' names '{pv}', which is not a "
                                        f"SKU attribute.")
            elif st == "component_ref":
                for key in ("name", "target"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: component_ref needs a string '{key}'.")
                ref = s.get("ref")
                if not isinstance(ref, dict) or ref.get("kind") not in _pricing_kinds(pr):
                    _vthrow(f"{where}: component_ref.ref must name the pricing kind '{pr['kind']}'"
                            + (f" or one of its extra_kinds ({', '.join(pr['extra_kinds'])})" if pr.get("extra_kinds") else "") + ".")
                if "qty" not in s or not _is_finite_number(s.get("qty")):
                    _vthrow(f"{where}: an item-list component_ref carries a numeric qty (the assembly shape).")
                for rk, rv in ref.items():
                    if rk == "kind":
                        continue
                    if rk not in readable:
                        _vthrow(f"{where}: component_ref.ref key '{rk}' is not a SKU attribute.")
                    if isinstance(rv, str) and rv.startswith("@") and rv[1:] not in readable:
                        _vthrow(f"{where}: component_ref.ref '{rk}' reads '{rv}', which is not a SKU attribute.")


def _validate_alias_of(cfg):
    """SLICE 3: the alias key's shape. Absent => nothing to check (byte-identical to before)."""
    if "alias_of" not in cfg:
        return
    alias = cfg.get("alias_of")
    if not isinstance(alias, dict):
        _vthrow("alias_of must be an object {discipline, category_id}.")
    unknown = set(alias.keys()) - {"discipline", "category_id"}
    if unknown:
        _vthrow(f"alias_of: unknown key(s): {', '.join(sorted(unknown))}.")
    for k in ("discipline", "category_id"):
        v = alias.get(k)
        if not isinstance(v, str) or not v.strip():
            _vthrow(f"alias_of needs a non-empty string '{k}'.")
    own_disc = (cfg.get("discipline") or "").strip()
    own_cat = (cfg.get("category_id") or "").strip()
    if alias["discipline"].strip() == own_disc and alias["category_id"].strip() == own_cat:
        _vthrow("alias_of may not point at the config itself.")
    # an alias holds nothing of its own -- the target's pipelines / definitions are THE definitions
    if cfg.get("pipelines"):
        _vthrow("an alias_of config must have EMPTY pipelines (the target's pipelines are used).")
    if cfg.get("attribute_definitions"):
        _vthrow("an alias_of config must have EMPTY attribute_definitions (the target's are used).")
_BAND_WHEN_RE = re.compile(r"^(<=|>=|<|>)\s*-?\d+(\.\d+)?$")


def _is_finite_number(v):
    """True only for a real finite int/float (rejects bool, None, NaN, +/-Inf, strings)."""
    if isinstance(v, bool) or v is None or not isinstance(v, (int, float)):
        return False
    return v == v and v not in (float("inf"), float("-inf"))


def _vthrow(msg):
    frappe.throw(msg, title="Invalid config")


_FROM_ATTR_SUFFIX = "_from_attr"
# RULING 2 (owner 2026-08-09): the `scale`-param half of the step function. Mirrors the interpreter's
# STEP_DIVISOR_SUFFIX -- keep the two strings identical or a config saves here and does nothing there.
_STEP_DIVISOR_SUFFIX = "_step_divisor"
# SLICE 5: the addition primitive's `scale`-param suffix. Mirrors the interpreter's CTX_PARAM_SUFFIX
# -- keep the two strings identical, for the same reason the line above says it: a config that saves
# here and does nothing there is the worst of both.
_FROM_CTX_SUFFIX = "_from_ctx"


# ELR-3a (owner R-R1 Q4): the range an assembly-step Pricing Input must stay in, by the arm that READS it -- derived from
# the configs, never a hand list of ids. A length (a map / derive arm) is more than 0, with no upper limit; a conduit
# fill (circuit_fit's usable) is more than 0 and at most 1. Inputs no arm reads keep only the general rule.
RANGE_LENGTH = "length"
RANGE_FILL = "fill"


def pricing_input_ranges(configs):
    """{pricing input id: RANGE_LENGTH | RANGE_FILL} over every pipeline of every config. PURE.

    Walks every `steps` list anywhere in a config (as `csv_exporter.pricing_input_used_by` does), maps each
    pricing-input `rate_ref` result to its input id within that pipeline, and types the inputs the four assembly arms
    read. A fill read anywhere wins over a length (the stricter range)."""
    from nirmaan_stack.services.boq_rate_master.csv_exporter import is_pricing_input_kind
    out = {}

    def keys_of(v):
        if isinstance(v, str):
            return [v]
        if isinstance(v, list):
            return [k for x in v for k in keys_of(x)]
        if isinstance(v, dict):
            return [k for x in v.values() for k in keys_of(x)]
        return []

    def walk(node):
        if isinstance(node, dict):
            steps = node.get("steps")
            if isinstance(steps, list):
                owner = {}
                for s in steps:
                    if (isinstance(s, dict) and s.get("step") == "rate_ref"
                            and is_pricing_input_kind((s.get("ref") or {}).get("kind"))
                            and isinstance((s.get("ref") or {}).get("item"), str)):
                        owner[s.get("result")] = s["ref"]["item"]
                for s in steps:
                    if not isinstance(s, dict):
                        continue
                    for arm in _ASSEMBLY_CTX_ARMS.get(s.get("step"), {}):
                        kind = RANGE_FILL if arm == "usable_from_ctx" else RANGE_LENGTH
                        for k in keys_of((s.get("params") or {}).get(arm)):
                            iid = owner.get(k)
                            if iid and out.get(iid) != RANGE_FILL:
                                out[iid] = kind
            for key in sorted(node):
                walk(node[key])
        elif isinstance(node, list):
            for v in node:
                walk(v)

    for cid in sorted(configs or {}):
        walk((configs or {})[cid])
    return out


_IMPACT_EXAMPLE_KEYS = {"id", "name", "source", "attrs", "no_change_reason"}
# VRF-2b (owner U6 A): an ITEM-LIST example -- `items` (each item's answers, keys of the list_spec definitions, a unit
# picker `<number>__unit` allowed), `unit` (the row's unit) and `inputs` (the Pricing Input ids whose panel shows it;
# absent = every input the category reads, the ELR-3a behaviour).
_IMPACT_EXAMPLE_KEYS = _IMPACT_EXAMPLE_KEYS | {"items", "unit", "inputs"}
# VRF-3b: an item-list example of a config with `extras` states the extras its row's price includes (the tick boxes)
_IMPACT_EXAMPLE_KEYS = _IMPACT_EXAMPLE_KEYS | {"includes"}


_BCS_MARGIN_FIELDS = ("supply_markup", "ratio")


def _validate_bcs_keys(cfg):
    """BCS-2 -- `bcs_default_margin` and `summary_inputs`, refused BY NAME. The margin is a REFERENCE to a Pricing Input, so a
    number anywhere in it is refused (owner 2026-11-22: "dont hardcode it"). PURE; whether the input exists: `bcs_problems`."""
    from nirmaan_stack.services.boq_rate_master.csv_exporter import is_pricing_input_kind
    m = cfg.get("bcs_default_margin")
    if m is not None:
        if not isinstance(m, dict) or set(m) != {"entries"} or not isinstance(m["entries"], list) or not m["entries"]:
            _vthrow("bcs_default_margin must be an object with a non-empty 'entries' list.")
        for i, e in enumerate(m["entries"]):
            where = "bcs_default_margin.entries[%d]" % i
            if not isinstance(e, dict) or not {"ref", "field"} <= set(e) or set(e) - {"components", "when", "ref", "field"}:
                _vthrow("%s must be an object with ref / field (and optional components / when)." % where)
            ref = e["ref"]
            if not isinstance(ref, dict) or set(ref) != {"kind", "item"} or not is_pricing_input_kind(ref.get("kind")) \
                    or not isinstance(ref.get("item"), str) or not ref["item"].strip():
                _vthrow("%s.ref must name a Pricing Input: {kind: a *_pricing_input kind, item: its id}." % where)
            if e["field"] not in _BCS_MARGIN_FIELDS:
                _vthrow("%s.field must be one of %s (a margin is READ from an input, never typed)." % (where, ", ".join(_BCS_MARGIN_FIELDS)))
            if "components" in e and (not isinstance(e["components"], list) or not e["components"]
                                      or not all(isinstance(x, str) and x.strip() for x in e["components"])):
                _vthrow("%s.components, when present, must be a non-empty list of component names." % where)
            if "when" in e and (not isinstance(e["when"], dict) or not e["when"]
                                or not all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in e["when"].values())):
                _vthrow("%s.when, when present, must map an attribute to the value it needs." % where)
    si = cfg.get("summary_inputs")
    if si is not None:
        if not isinstance(si, list) or not si or not all(isinstance(x, str) and x.strip() for x in si) or len(set(si)) != len(si):
            _vthrow("summary_inputs must be a non-empty list of unique Pricing Input ids.")


def bcs_problems(configs, rates_by_input):
    """BCS-2 -- the CROSS-ITEM half of the two keys, PURE: `rates_by_input` = {(kind, id): its rates} of every active Pricing
    Input. A margin must resolve to an input carrying that field as a finite number (a `ratio` above 0); a summary input must
    exist with a number. Returns the sentences in config order."""
    out = []
    for c in configs or []:
        if not isinstance(c, dict):
            continue
        own = str(c.get("category_id") or "").strip()
        margin = c.get("bcs_default_margin")
        for i, e in enumerate((margin.get("entries") or []) if isinstance(margin, dict) else []):
            key = ((e.get("ref") or {}).get("kind"), (e.get("ref") or {}).get("item"))
            rates = (rates_by_input or {}).get(key)
            where = f"'{own}' bcs_default_margin.entries[{i}]"
            if rates is None:
                out.append(f"{where}: '{key[1]}' is not an active Pricing Input.")
                continue
            v = rates.get(e.get("field"))
            if not _is_finite_number(v) or (e.get("field") == "ratio" and not v > 0):
                out.append(f"{where}: '{key[1]}' carries no usable '{e.get('field')}'.")
        for iid in c.get("summary_inputs") or []:
            hit = [r for (_k, item), r in (rates_by_input or {}).items() if item == iid]
            if not hit:
                out.append(f"'{own}' summary_inputs: '{iid}' is not an active Pricing Input.")
            elif not any(_is_finite_number(v) for v in (hit[0] or {}).values()):
                out.append(f"'{own}' summary_inputs: '{iid}' carries no number.")
    return out


def _bcs_input_rates(discipline, items, kinds):
    """{(kind, id): rates} of the Pricing Inputs a write is checked against: the payload's own items, else the active ones."""
    from nirmaan_stack.services.boq_rate_master.csv_exporter import is_pricing_input_kind
    pool = list(items) if items is not None else []
    have = {it.get("kind") for it in pool if isinstance(it, dict)}
    db_kinds = sorted(k for k in kinds if k not in have)
    if db_kinds:
        for row in frappe.get_all("BoQ Rate Master Item",
                                  filters={"discipline": discipline, "active": 1, "kind": ["in", db_kinds]},
                                  fields=["kind", "attributes", "rates"]):
            a = frappe.parse_json(row.attributes) if isinstance(row.attributes, str) else row.attributes
            r = frappe.parse_json(row.rates) if isinstance(row.rates, str) else row.rates
            pool.append({"kind": row.kind, "attributes": a or {}, "rates": r or {}})
    return {(it.get("kind"), (it.get("attributes") or {}).get("item")): (it.get("rates") or {})
            for it in pool if isinstance(it, dict) and is_pricing_input_kind(it.get("kind"))}


def _validate_impact_examples(cfg):
    """ELR-3a -- `impact_examples`, refused BY NAME: a list of objects, each with a unique string id, a name and an
    `attrs` object whose every key is a declared attribute id (an undeclared one would be read by nothing and the
    example would price something other than what it names); `source` / `no_change_reason`, when present, are text."""
    ex = cfg.get("impact_examples")
    if ex is None:
        return
    if not isinstance(ex, list) or not ex:
        _vthrow("impact_examples must be a non-empty list of examples.")
    defs = {d.get("id") for d in (cfg.get("attribute_definitions") or []) if isinstance(d, dict)}
    seen = set()
    for i, e in enumerate(ex):
        where = "impact_examples[%d]" % i
        if not isinstance(e, dict):
            _vthrow("%s must be an object." % where)
        unknown = set(e) - _IMPACT_EXAMPLE_KEYS
        if unknown:
            _vthrow("%s carries unknown key(s): %s." % (where, ", ".join(sorted(unknown))))
        for key in ("id", "name"):
            if not isinstance(e.get(key), str) or not e.get(key).strip():
                _vthrow("%s needs a non-empty string '%s'." % (where, key))
        if e["id"] in seen:
            _vthrow("%s repeats the id '%s'." % (where, e["id"]))
        seen.add(e["id"])
        for key in ("source", "no_change_reason"):
            if key in e and (not isinstance(e[key], str) or not e[key].strip()):
                _vthrow("%s '%s', when present, must be non-empty text." % (where, key))
        if "inputs" in e and (not isinstance(e["inputs"], list) or not e["inputs"]
                              or not all(isinstance(x, str) and x.strip() for x in e["inputs"])):
            _vthrow("%s ('%s'): 'inputs', when present, must be a non-empty list of Pricing Input ids." % (where, e["id"]))
        if "items" in e:
            # VRF-2b (U6 A): the item-list shape -- items + unit, no row attributes
            ls_defs = {d.get("id") for d in (((cfg.get("list_spec") or {}).get("attribute_definitions")) or []) if isinstance(d, dict)}
            if not ls_defs:
                _vthrow("%s ('%s'): 'items' needs an item-list category (list_spec attribute definitions)." % (where, e["id"]))
            its = e["items"]
            if not isinstance(its, list) or not its or not all(isinstance(x, dict) and x for x in its):
                _vthrow("%s ('%s'): 'items' must be a non-empty list of non-empty objects." % (where, e["id"]))
            for it in its:
                for k, v in it.items():
                    base = k[:-len("__unit")] if k.endswith("__unit") else k
                    if base not in ls_defs:
                        _vthrow("%s ('%s'): item attribute '%s' is not a list_spec definition of this category." % (where, e["id"], k))
                    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
                        _vthrow("%s ('%s'): item attribute '%s' must be a text or a number." % (where, e["id"], k))
            if not isinstance(e.get("unit"), str) or not e["unit"].strip():
                _vthrow("%s ('%s'): an item-list example needs its row 'unit'." % (where, e["id"]))
            if "attrs" in e:
                _vthrow("%s ('%s'): an item-list example carries 'items', not 'attrs'." % (where, e["id"]))
            if "includes" in e:
                inc = e["includes"]
                if not ((cfg.get("list_spec") or {}).get("pricing") or {}).get("extras"):
                    _vthrow("%s ('%s'): 'includes' needs a config with list_spec.pricing.extras." % (where, e["id"]))
                # VRF-5 (owner ANSWER 5): an example may name the config's accessories too
                acc_ids = [a.get("id") for a in ((((cfg.get("list_spec") or {}).get("pricing") or {}).get("extras") or {}).get("accessories") or []) if isinstance(a, dict)]
                if not isinstance(inc, str) or not inc.strip() or any(x.strip() not in list(_EXTRAS_INCLUDE_IDS) + acc_ids for x in inc.split(",")):
                    _vthrow("%s ('%s'): 'includes' must list include ids (%s), comma-separated." % (where, e["id"], ", ".join(list(_EXTRAS_INCLUDE_IDS) + acc_ids)))
            continue
        if "unit" in e:
            _vthrow("%s ('%s'): 'unit' belongs to an item-list example (with 'items')." % (where, e["id"]))
        if "includes" in e:
            _vthrow("%s ('%s'): 'includes' belongs to an item-list example (with 'items')." % (where, e["id"]))
        attrs = e.get("attrs")
        if not isinstance(attrs, dict) or not attrs:
            _vthrow("%s needs a non-empty 'attrs' object." % where)
        for k, v in attrs.items():
            if k not in defs:
                _vthrow("%s ('%s'): attribute '%s' is not declared by this category." % (where, e["id"], k))
            if not isinstance(v, (str, int, float)) or isinstance(v, bool):
                _vthrow("%s ('%s'): attribute '%s' must be a text or a number." % (where, e["id"], k))


def _validate_assembly_ctx_arms(s, st, arms, rate_ref_results, where):
    """ELR-3a -- the four assembly-step arms on one step. Refuses BY NAME: a literal and its `_from_ctx` together (a
    replacement, never a merge -- letting one win is how a migrated value silently keeps its old number); a shape the
    interpreter cannot run; and a ctx key no `rate_ref` of this pipeline loads (it would refuse every row at run time,
    naming the key -- caught here instead, at save)."""
    p = s.get("params") or {}
    if not isinstance(p, dict):
        return
    for arm, literal in arms.items():
        if arm not in p:
            continue
        if literal in p:
            _vthrow(
                f"{where}: '{arm}' REPLACES '{literal}', so do not set both on a '{st}' step. Remove the literal "
                f"'{literal}' -- leaving it is how a migrated value silently keeps its old number."
            )
        v = p[arm]
        if arm == "default_from_ctx":
            keys = [v] if isinstance(v, str) and v.strip() else None
        elif arm == "usable_from_ctx":
            ok = isinstance(v, dict) and v and all(
                isinstance(ks, list) and ks and all(isinstance(k, str) and k.strip() for k in ks) for ks in v.values())
            keys = [k for ks in v.values() for k in ks] if ok else None
        else:
            ok = isinstance(v, dict) and v and all(isinstance(k, str) and k.strip() for k in v.values())
            keys = list(v.values()) if ok else None
        if keys is None:
            shape = {"default_from_ctx": "a computed-value key (a string)",
                     "usable_from_ctx": "an object of conduit_type -> [computed-value key per size]"}.get(
                         arm, "an object of name -> computed-value key")
            _vthrow(f"{where}: '{arm}' must be {shape}.")
        for k in keys:
            if k not in rate_ref_results:
                _vthrow(
                    f"{where}: '{arm}' reads '{k}', which no rate_ref of this pipeline loads -- every row would "
                    "refuse. Add the rate_ref that reads the Pricing Input, or fix the key."
                )
        if arm == "constants_from_ctx":
            idents = {t.get("ident") for t in (p.get("terms") or []) if isinstance(t, dict)}
            for ck in v:
                if ck in idents:
                    _vthrow(f"{where}: derive_attribute constant '{ck}' collides with a term ident.")


def _validate_params(params, where):
    """EA-4 ext-a: two narrowly-scoped relaxations, both making this validator agree with what the
    interpreter is EXPLICITLY built to execute (ratePipelineInterpreter.ts `s.params ?? {}`) and with
    what the shipped asset already contains. Discovered because cabletray_raceway / popup_boxes could
    not be saved through RM-4b AT ALL.

    (1) params is OPTIONAL. A conditional `component` carries its params PER CONDITION, so it has no
        top-level block at all -- that is the whole point of the shape, not an omission.
    (2) a `*_from_attr` param binds an ATTRIBUTE ID, so it is necessarily a string (EA-1's
        value-from-attribute shape, e.g. popup_boxes `module_count_from_attr: "module_count"`).
        The exemption is scoped to that SUFFIX ONLY -- any other param carrying a string is still an
        error, so a genuine typo is still caught.
    """
    if params is None:
        return
    if not isinstance(params, dict):
        _vthrow(f"{where}: params must be an object.")
    for k, v in params.items():
        if isinstance(k, str) and k.endswith(_FROM_ATTR_SUFFIX):
            if not isinstance(v, str) or not v.strip():
                _vthrow(
                    f"{where}: parameter '{k}' must be a non-empty attribute id (a string)."
                )
            continue
        # SLICE 5, and the SAME relaxation as (2) above for the same reason: a `*_from_ctx` param
        # binds a COMPUTED (`ctx`) key -- the addition primitive -- so it is necessarily a string.
        # Without this the validator rejects a step the interpreter is explicitly built to execute,
        # which is precisely the failure mode the docstring above records for `*_from_attr`: the
        # popup config could not be saved or validated AT ALL. Scoped to the SUFFIX only, so any
        # other string-valued param is still an error.
        if isinstance(k, str) and k.endswith(_FROM_CTX_SUFFIX):
            if not isinstance(v, str) or not v.strip():
                _vthrow(
                    f"{where}: parameter '{k}' must be a non-empty computed-value key (a string)."
                )
            continue
        # RULING 2: `<ident>_step_divisor` pairs with `<ident>_from_attr` and turns that binding into
        # the STEP FUNCTION (ceil(raw / divisor)). It is a NUMBER, so the generic rule below would
        # already accept it -- but only a POSITIVE one does anything: the interpreter treats zero or
        # negative as "no divisor" and binds the raw value, so a typo would silently ship a linear
        # multiplier wearing a stepped config. Both halves are checked here.
        if isinstance(k, str) and k.endswith(_STEP_DIVISOR_SUFFIX):
            if not _is_finite_number(v) or v <= 0:
                _vthrow(f"{where}: parameter '{k}' must be a positive finite number (a step divisor).")
            partner = f"{k[: -len(_STEP_DIVISOR_SUFFIX)]}{_FROM_ATTR_SUFFIX}"
            if partner not in params:
                _vthrow(
                    f"{where}: parameter '{k}' needs its '{partner}' partner; on its own it does nothing."
                )
            continue
        if not _is_finite_number(v):
            _vthrow(f"{where}: parameter '{k}' must be a finite number.")


def _validate_catalogue_declarations(cfg):
    """CAT-1: `unstocked_answers` / `catalogue_excludes` = {question id: [non-empty strings]}, each question one the config
    asks (a top-level or list_spec attribute definition)."""
    ls = cfg.get("list_spec") if isinstance(cfg.get("list_spec"), dict) else {}
    asked = {d.get("id") for d in (cfg.get("attribute_definitions") or []) + (ls.get("attribute_definitions") or [])
             if isinstance(d, dict)}
    for key in ("unstocked_answers", "catalogue_excludes"):
        if key not in cfg:
            continue
        v = cfg[key]
        if not isinstance(v, dict) or not v:
            _vthrow(f"{key} must be a non-empty object {{question id: [values]}}.")
        for q, vals in v.items():
            if q not in asked:
                _vthrow(f"{key}.{q}: the config asks no question '{q}'.")
            if not isinstance(vals, list) or not vals or not all(isinstance(x, str) and x.strip() for x in vals):
                _vthrow(f"{key}.{q} must be a non-empty list of non-empty strings.")
            if len(set(vals)) != len(vals):
                _vthrow(f"{key}.{q} names a value twice.")


def _validate_config(cfg):
    """Full structural validation of a whole category config. Returns the map of attribute id ->
    referencing-locations (for the reference guard). Raises a named frappe.ValidationError on the first
    problem; the caller writes NOTHING on a raise."""
    if not isinstance(cfg, dict):
        _vthrow("config must be an object.")
    unknown = set(cfg.keys()) - _KNOWN_CONFIG_KEYS
    if unknown:
        _vthrow(f"Unknown top-level config key(s): {', '.join(sorted(unknown))}.")
    if "live_reading" in cfg and (cfg["live_reading"] is not True or not all(str(k).endswith("_pricing_input") for k in (cfg.get("item_kinds") or [""]))):
        _vthrow("live_reading must be true, on a Pricing Inputs category only.")
    _validate_alias_of(cfg)  # SLICE 3: shape of the alias key; a no-op for every config without it
    _validate_list_spec(cfg)  # SLICE 4: the item-list mode's per-item schema; a no-op for every other config
    _validate_derived_rates(cfg)      # SLICE 12a: the derived-cost declaration; a no-op without the key
    _validate_rate_composition(cfg)   # SLICE 12a: the cost-parts composition; a no-op without the key
    _validate_column_order(cfg)       # SLICE 12c FINISH: the presentation order; a no-op without the key
    _validate_impact_examples(cfg)    # ELR-3a: the impact panel's worked examples; a no-op without the key
    _validate_catalogue_declarations(cfg)   # CAT-1: unstocked_answers / catalogue_excludes shape; a no-op without the keys
    _validate_bcs_keys(cfg)           # BCS-2: the cost-margin reference and the BoQ-summary inputs; a no-op without the keys
    _validate_top_code_targets(cfg)   # CAT-3b: an attribute-mode config's code_targets shape; a no-op without the key

    # attribute_definitions ------------------------------------------------------------------
    defs = cfg.get("attribute_definitions")
    if not isinstance(defs, list):
        _vthrow("attribute_definitions must be a list.")
    def_ids = set()
    for i, d in enumerate(defs):
        if not isinstance(d, dict):
            _vthrow(f"attribute_definitions[{i}] must be an object.")
        did = d.get("id")
        if not isinstance(did, str) or not did.strip():
            _vthrow(f"attribute_definitions[{i}] needs a non-empty string id.")
        if did in def_ids:
            _vthrow(f"Duplicate attribute definition id '{did}'.")
        def_ids.add(did)
        if not isinstance(d.get("label"), str) or not d.get("label"):
            _vthrow(f"attribute definition '{did}' needs a label.")
        # TWO WAYS (owner 2026-09-10) -- THE DEF-LEVEL KEY ALLOWLIST. Until now attribute definitions had
        # no allowlist (the config's top level has `_KNOWN_CONFIG_KEYS`; defs had none), so a misspelled
        # key was silently ignored. That is exactly the failure `extract_as` cannot afford: a typo would
        # ship the old behaviour -- the model handed a closed list -- with no signal, which is how a live
        # tender row priced an 80 mm tray as 50. Unknown keys are now rejected BY NAME.
        unknown_def_keys = set(d.keys()) - _KNOWN_DEF_KEYS
        if unknown_def_keys:
            _vthrow(
                f"attribute definition '{did}' carries unknown key(s): "
                f"{', '.join(sorted(unknown_def_keys))}. Known: {', '.join(sorted(_KNOWN_DEF_KEYS))}."
            )
        # `extract_as: "number"` -- show the list ON SCREEN, ask the MODEL for a free number. Only the
        # literal "number" is meaningful, and only on a `number_choice` (a `choice` list is a catalogue
        # pick and must stay closed; a `number` is already free).
        if "extract_as" in d:
            if d.get("extract_as") != "number":
                _vthrow(f"attribute '{did}' extract_as must be the literal \"number\" (got {d.get('extract_as')!r}).")
            if d.get("type") != "number_choice":
                _vthrow(f"attribute '{did}' extract_as is only meaningful on a number_choice (type is {d.get('type')!r}).")
        # CONDUIT TRADE SIZE (v63): `inch_trade_mm` is the inch -> TRADE-size table the extraction corrector
        # applies IN CODE (never `x 25.4`). Its shape is guarded because a typo here is silent: a malformed
        # key would leave every inch-stated size at the model's arithmetic and the ladder would buy the
        # wrong rung. It rides only on a def the model reads as a free number (`extract_as: "number"`) --
        # on a closed list the coercer would null the free value before the corrector ever saw it.
        if "inch_trade_mm" in d:
            table = d.get("inch_trade_mm")
            if not isinstance(table, dict) or not table:
                _vthrow(f"attribute '{did}' inch_trade_mm must be a non-empty object of inch text -> millimetres.")
            if d.get("extract_as") != "number":
                _vthrow(f"attribute '{did}' inch_trade_mm requires extract_as \"number\" on the same definition.")
            for k, v in table.items():
                if not isinstance(k, str) or not re.fullmatch(r"\d+(?: \d+/\d+)?|\d+/\d+", k.strip()):
                    _vthrow(f"attribute '{did}' inch_trade_mm key {k!r} must be an inch fraction such as \"3/4\", \"1\" or \"1 1/2\".")
                if not _is_finite_number(v) or v <= 0:
                    _vthrow(f"attribute '{did}' inch_trade_mm[{k!r}] must be a positive number of millimetres.")
        # CP2: `number_choice` is the THIRD type -- a DROPDOWN that produces a NUMBER. It exists
        # because item matching is strict identity, so a dropdown over a numeric catalog column
        # (cable cores, thickness) must not emit the string "3" against a stored 3.
        if d.get("type") not in ("choice", "number", "number_choice"):
            _vthrow(
                f"attribute definition '{did}' type must be 'choice', 'number' or 'number_choice'."
            )
        # EA-4a: a choice may declare `values_from` (allowed values resolved from the live master at
        # extraction time) INSTEAD of a static `values` list -- point_wiring's switch/socket/plate selects.
        # CP2: a number_choice is a dropdown too, so it carries the SAME requirement -- a picker with
        # neither a values list nor a values_from source would render empty and price nothing.
        if (
            d.get("type") in ("choice", "number_choice")
            and not d.get("values_from")
            and (not isinstance(d.get("values"), list) or not d.get("values"))
        ):
            _vthrow(
                f"{d.get('type')} attribute '{did}' needs a non-empty values list (or values_from)."
            )
        # EA-4a-r: allow_none (bool) marks a POSITIVELY-ABSENT-capable component; disables_when_none is the
        # list of dependent attr ids greyed/cleared when it is set to "None" (pass-through, shape-checked).
        if "allow_none" in d and not isinstance(d.get("allow_none"), bool):
            _vthrow(f"attribute '{did}' allow_none must be true/false.")
        # SLICE 2d: `panel: false` hides an attribute from the PRICING PANEL only -- it is NOT
        # `selector`, which also removes it from the AI prompt. Shape-checked exactly like
        # allow_none.
        #
        # NOTE for the next reader: attribute definitions have NO key allowlist here (unlike the
        # config's top-level `_KNOWN_CONFIG_KEYS`), so an unregistered key was never rejected and
        # `panel` did not strictly need a change to be saveable. It gets this guard anyway, because a
        # flag whose TYPE is unchecked fails silently: a string "false" is truthy in the frontend, so
        # the attribute would keep rendering with nothing to say why.
        if "panel" in d and not isinstance(d.get("panel"), bool):
            _vthrow(f"attribute '{did}' panel must be true/false.")
        dwn = d.get("disables_when_none")
        if dwn is not None and (not isinstance(dwn, list) or not all(isinstance(x, str) and x for x in dwn)):
            _vthrow(f"attribute '{did}' disables_when_none must be a list of attribute ids.")

    # pipelines ------------------------------------------------------------------------------
    # EA-2: an EMPTY pipelines dict is ACCEPTED -- a DATA-ONLY config (definitions + items, no
    # derivation yet), the owner's in-system authoring path (e.g. lighting_mgmt_system). A NON-empty
    # pipelines object is still validated fully, pipeline by pipeline, below.
    pipelines = cfg.get("pipelines")
    if not isinstance(pipelines, dict):
        _vthrow("pipelines must be an object.")
    referenced = {}  # attr id -> [locations] (for the reference guard's named error)

    def _ref(attr, loc):
        referenced.setdefault(attr, []).append(loc)

    # THE MAP-TARGET CARVE-OUT (catalog_fit, v63; widened to every attribute-id read on 2026-09-10).
    # A name a `map_attribute` step CREATES (`params.result_attr`, written into the selection at run
    # time) is a legal read for anything that reads the selection -- a catalog_fit `where` "@" ref
    # (industrial_sockets' `@mcb_pole`), a component_ref `qty.from_attr` / `qty.if_attr` key
    # (wiring_cabling's `conduit_included` is BOTH a def and a map target), a circuit_fit
    # `absent_when.attr`. Such a name needs no definition; every other name must be one. Computed
    # ONCE, over every pipeline, so the two kinds of reader can never disagree about what is legal.
    map_targets = {
        (mst.get("params") or {}).get("result_attr")
        for mpl in pipelines.values() if isinstance(mpl, dict)
        for mst in (mpl.get("steps") or []) if isinstance(mst, dict) and mst.get("step") == "map_attribute"
    }

    def _ref_or_map(attr, loc):
        if attr not in map_targets:
            _ref(attr, loc)

    for pid, p in pipelines.items():
        if not isinstance(p, dict):
            _vthrow(f"pipeline '{pid}' must be an object.")
        if not isinstance(p.get("output"), list) or not all(isinstance(o, str) for o in p["output"]):
            _vthrow(f"pipeline '{pid}': output must be a list of strings.")
        steps = p.get("steps")
        if not isinstance(steps, list) or not steps:
            _vthrow(f"pipeline '{pid}': steps must be a non-empty list.")
        # DECLARED CTX BINDS, in step order (2026-09-10). A component_ref `qty.from_fit` reads a
        # COMPUTED value out of the run scope (`ctx[key]`), never the selection -- the point_wiring
        # conduit count (`conduit_qty`, a circuit_fit `binds` entry) and the blank-plate count
        # (`blank_count`, a module_fit `blanks.bind`). So it is checked against the binds DECLARED by
        # an EARLIER step of the SAME pipeline, the way `module_fit blanks.from_ladder` is checked
        # against the ladders declared in its own step -- NOT against the attribute definitions,
        # where a plain `_ref` would refuse every one of the nine shipped uses. A bind declared by a
        # LATER step is refused too: the interpreter reads ctx in step order, so it would be
        # undefined at the read and the row would refuse with "quantity not provided".
        ctx_binds = set()
        # ELR-3a: the keys the pipeline's `rate_ref` preamble loads. The hoist runs it before every other step, so an
        # assembly arm may name one whatever position the mint appended it at.
        rate_ref_results = {
            s.get("result") for s in steps
            if isinstance(s, dict) and s.get("step") == "rate_ref" and isinstance(s.get("result"), str)
        }
        for si, s in enumerate(steps):
            where = f"pipeline '{pid}' step {si}"
            if not isinstance(s, dict):
                _vthrow(f"{where}: must be an object.")
            st = s.get("step")
            if st not in _KNOWN_STEP_TYPES:
                _vthrow(f"{where}: unknown step type '{st}'.")
            # SLICE 12b(A): `pricing_input` declares a step part of the PRICING-INPUT PREAMBLE, which
            # the interpreter HOISTS to the front of the pipeline. It exists so the mint can APPEND the
            # preamble and leave every original steps[N] index in the asset untouched.
            #
            # A `rate_ref` hoists by TYPE and needs no flag. A `scale` needs the flag because it is the
            # only other preamble shape -- and it is refused anywhere else, because an ordinary step
            # reads a RUNNING VALUE and hoisting one would read it before it exists. That is a moved
            # price with nothing on screen to show it, so the flag is refused BY NAME rather than
            # quietly ignored.
            if "pricing_input" in s:
                if not isinstance(s["pricing_input"], bool):
                    _vthrow(f"{where}: 'pricing_input' must be true or false.")
                if s["pricing_input"] and st not in ("rate_ref", "scale"):
                    _vthrow(
                        f"{where}: 'pricing_input' is only read on a rate_ref or a scale, not on a "
                        f"'{st}'. The preamble is hoisted ahead of every other step, and a step that "
                        "reads a running value cannot be hoisted."
                    )
            # SLICE 12b(A): a `<ident>_from_ctx` param only does something on a step type that BINDS one.
            # The standing rule is that the validator refuses a key the interpreter cannot run on that
            # shape, by name, rather than implementing it -- a `_from_ctx` on (say) a `roundup` would
            # save cleanly and be read by nothing, which is how a wrong price hides.
            if st not in _CTX_ARM_STEPS:
                arms = _ASSEMBLY_CTX_ARMS.get(st, {})
                for pk in (s.get("params") or {}):
                    if isinstance(pk, str) and pk.endswith(_FROM_CTX_SUFFIX) and pk not in arms:
                        _vthrow(
                            f"{where}: '{pk}' is not read on a '{st}' step. A computed-value binding "
                            f"only works on: {', '.join(sorted(_CTX_ARM_STEPS))}"
                            + (f"; on a '{st}' only {', '.join(sorted(arms))}." if arms else ".")
                        )
                if arms:
                    _validate_assembly_ctx_arms(s, st, arms, rate_ref_results, where)
            # SLICE 12b(A): a rate stage may take its multiplier from ctx. It is a KEY, so a string; and
            # it REPLACES `mult`, so a stage carrying both is refused -- letting both apply would
            # silently square the migration, and that is not a thing a reader would notice.
            for gi, stage in enumerate(s.get("rate_stages") or []):
                if not isinstance(stage, dict) or "mult_from_ctx" not in stage:
                    continue
                mv = stage.get("mult_from_ctx")
                if not isinstance(mv, str) or not mv.strip():
                    _vthrow(f"{where} stage {gi}: 'mult_from_ctx' must be a non-empty computed-value key.")
                if _is_finite_number(stage.get("mult")) and stage.get("mult") != 1.0:
                    _vthrow(
                        f"{where} stage {gi}: 'mult_from_ctx' REPLACES 'mult', so do not set both. "
                        f"Remove the literal mult ({stage.get('mult')}) -- leaving it is how a migrated "
                        "value silently keeps its old number."
                    )
            if st == "match_master_row":
                params = s.get("params")
                if not isinstance(params, dict) or not isinstance(params.get("kind"), str) or not params.get("kind"):
                    _vthrow(f"{where}: match_master_row needs params.kind (a string).")
            elif st == "apply_effective_multiplier":
                for key in ("target", "result", "formula"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: apply_effective_multiplier needs a string '{key}'.")
                ctx_binds.add(s["result"])
                conds = s.get("conditions")
                if not isinstance(conds, list) or not conds:
                    _vthrow(f"{where}: needs a non-empty conditions list.")
                for ci, c in enumerate(conds):
                    if not isinstance(c, dict):
                        _vthrow(f"{where} condition {ci}: must be an object.")
                    when = c.get("when")
                    if not isinstance(when, dict) or not when:
                        _vthrow(f"{where} condition {ci}: 'when' must be a non-empty object of attribute = value.")
                    for wk, wv in when.items():
                        if isinstance(wv, (dict, list)):
                            _vthrow(
                                f"{where} condition {ci}: predicate '{wk}' must be an exact value "
                                "(attribute = value); range/in predicates are not executable."
                            )
                        _ref(wk, f"{where} condition {ci}")
                    _validate_params(c.get("params"), f"{where} condition {ci}")
            elif st == "scale":
                for key in ("target", "result", "formula"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: scale needs a string '{key}'.")
                _validate_params(s.get("params"), where)
                ctx_binds.add(s["result"])
            elif st == "rate_ref":
                # SLICE 12b(A). Required: ref.kind, target, result. `result` joins ctx_binds so a later
                # step's `_from_ctx` can name it.
                ref = s.get("ref")
                if not isinstance(ref, dict) or not isinstance(ref.get("kind"), str) or not ref.get("kind"):
                    _vthrow(f"{where}: rate_ref needs ref.kind (a string).")
                for key in ("target", "result"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: rate_ref needs a string '{key}'.")
                for bad in _RATE_REF_FORBIDDEN:
                    if bad in s:
                        _vthrow(
                            f"{where}: rate_ref must not carry '{bad}'. A pricing input is a single "
                            "number, not a component: read it with rate_ref and use it in a later step."
                        )
                # every non-kind ref value is a literal or an "@bound" attribute; a bound one is
                # reference-guarded exactly as component_ref's are.
                for rk, rv in ref.items():
                    if rk in ("kind", "attributes"):
                        continue
                    if isinstance(rv, str) and rv.startswith("@"):
                        _ref(rv[1:], f"{where} rate_ref")
                ctx_binds.add(s["result"])
            elif st == "roundup":
                if not isinstance(s.get("target"), str) or not s.get("target"):
                    _vthrow(f"{where}: roundup needs a string 'target'.")
                params = s.get("params")
                if not isinstance(params, dict) or not _is_finite_number(params.get("digits")):
                    _vthrow(f"{where}: roundup needs params.digits (a finite number).")
                # DU-1 (owner QR-1 (c)): `mode: "half_up"` = Excel ROUND; absent = ROUNDUP
                if "mode" in params and params["mode"] != "half_up":
                    _vthrow(f"{where}: roundup params.mode may only be 'half_up'.")
            elif st == "component":
                # EA-4 ext-a: `target` is OPTIONAL -- a conditional component whose formula is
                # param-only reads no price off the matched row (e.g. the tray's ceiling_accessories,
                # formula "accessories_per_mtr"). The interpreter already treats it as optional
                # (`if (s.target !== undefined)`); this validator was stricter than its own executor.
                # Present-but-blank is still an error, so a real typo is still caught.
                for key in ("name", "formula"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: component needs a string '{key}'.")
                if "target" in s and (not isinstance(s.get("target"), str) or not s.get("target")):
                    _vthrow(f"{where}: component 'target', when present, must be a non-empty string.")
                _validate_params(s.get("params"), where)
                # THE COMPONENT'S OWN CONDITIONS (2026-09-10). The interpreter EXECUTES a `component`
                # step's `conditions` exactly as it executes component_ref's (find the first `when`
                # that exact-matches the selection, bind its `params`, else "no matching condition");
                # cabletray_raceway's cover / accessories / refilling / cutting components run on it
                # today. Until now this block was validated NOWHERE -- no `_ref` on the `when` keys,
                # no exact-value check, no `_validate_params` on `cond.params` -- so a typo'd key
                # would silently never match and a range predicate would silently never fire.
                # Validated the way component_ref's block already is.
                conds = s.get("conditions")
                if conds is not None:
                    if not isinstance(conds, list):
                        _vthrow(f"{where}: component conditions must be a list.")
                    for ci, c in enumerate(conds):
                        if not isinstance(c, dict):
                            _vthrow(f"{where} condition {ci}: must be an object.")
                        when = c.get("when")
                        if not isinstance(when, dict) or not when:
                            _vthrow(f"{where} condition {ci}: 'when' must be a non-empty object of attribute = value.")
                        for wk, wv in when.items():
                            if isinstance(wv, (dict, list)):
                                _vthrow(
                                    f"{where} condition {ci}: predicate '{wk}' must be an exact value "
                                    "(attribute = value); range/in predicates are not executable."
                                )
                            _ref(wk, f"{where} condition {ci}")
                        _validate_params(c.get("params"), f"{where} condition {ci}")
            elif st == "component_ref":
                # EA-2c legacy: base from a referenced row (ref.kind + optional ref.attributes) priced by
                # `formula`. EA-4a assembly: ref attrs INLINE (values literal | "@attr" | "@fitted_size"),
                # priced by rate_stages x qty (no formula). name + target always required; formula required
                # ONLY for the legacy shape.
                is_assembly = s.get("rate_stages") is not None or s.get("qty") is not None
                required = ("name", "target") if is_assembly else ("name", "target", "formula")
                for key in required:
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: component_ref needs a string '{key}'.")
                # REJECT WHAT CANNOT RUN (2026-09-10). The interpreter's component_ref branch splits on
                # shape: the ASSEMBLY shape (rate_stages / qty) prices `stageRate x qty` and `continue`s
                # BEFORE the legacy code that reads `conditions`, `params` and `formula`; the LEGACY
                # shape (ref.attributes + formula) never reads `none_skips`, which only the assembly
                # branch tests. Each was accepted here -- the conditions block below landed one day
                # BEFORE the assembly shape and was never re-scoped -- so a key could sit in a config
                # looking live while doing nothing at all. Measured before refusing: 79 assembly steps
                # live and NOT ONE, in any asset back to v12, has ever carried any of the three; the
                # only two legacy steps (earthing's bus-bar adder) carry `conditions` and EXECUTE it;
                # no legacy step has ever carried `none_skips`. The RM-4b editor cannot author any of
                # them. Refused by name rather than implemented: the legacy semantics bind
                # `cond.params` into a `formula`, and the assembly shape has neither, so there is no
                # meaning to execute -- that would be a new feature wearing a repair's name.
                if is_assembly:
                    for dead in ("conditions", "params", "formula"):
                        if dead in s:
                            _vthrow(
                                f"{where}: an assembly-shape component_ref (rate_stages / qty) carries "
                                f"'{dead}', which the interpreter never reads on this shape -- it would "
                                f"validate and silently do nothing. Remove it, or drop rate_stages/qty "
                                f"to make this a formula-priced (legacy) step."
                            )
                elif "none_skips" in s:
                    _vthrow(
                        f"{where}: a formula-priced (legacy) component_ref carries 'none_skips', which "
                        f"the interpreter reads only on the assembly shape (rate_stages / qty) -- it "
                        f"would validate and silently do nothing. Remove it."
                    )
                if is_assembly:
                    rs = s.get("rate_stages")
                    if rs is not None:
                        if not isinstance(rs, list):
                            _vthrow(f"{where}: component_ref rate_stages must be a list.")
                        for ri, stage in enumerate(rs):
                            # SLICE 12b(A): a stage takes its multiplier EITHER from a literal `mult` OR
                            # from a Pricing Input via `mult_from_ctx` -- exactly one of the two. Before
                            # the inputs existed only the literal was possible, so this check asked for
                            # it unconditionally; a migrated stage has no literal BY DESIGN, because
                            # leaving one is how a migrated value silently keeps its old number.
                            if not isinstance(stage, dict):
                                _vthrow(f"{where}: rate_stages[{ri}] must be an object.")
                            has_lit = _is_finite_number(stage.get("mult"))
                            has_ctx = isinstance(stage.get("mult_from_ctx"), str) and stage["mult_from_ctx"].strip()
                            if not has_lit and not has_ctx:
                                _vthrow(
                                    f"{where}: rate_stages[{ri}] needs a finite 'mult' or a "
                                    "'mult_from_ctx' naming a pricing input."
                                )
                            if stage.get("round") is not None and stage.get("round") not in ("up0", "up-1"):
                                _vthrow(f"{where}: rate_stages[{ri}].round must be 'up0' or 'up-1'.")
                            # point_wiring RUNS: an OPTIONAL attribute-bound factor folded in before this
                            # stage's rounding. REFERENCE-GUARDED so a typo'd id cannot pass silently
                            # (absent means 1 at runtime, so an unguarded typo would read as "no runs").
                            mfa = stage.get("mult_from_attr")
                            if mfa is not None:
                                if not isinstance(mfa, str) or not mfa:
                                    _vthrow(f"{where}: rate_stages[{ri}].mult_from_attr must be an attribute id.")
                                _ref(mfa, f"{where} (rate_stages[{ri}].mult_from_attr)")
                            # RULING 2 (owner 2026-08-09): THE STEP FUNCTION. The mult_from_attr factor
                            # becomes ceil(raw / divisor) -- wire install steps in threes while supply
                            # and BCS stay linear. It names a NUMBER (no attribute to _ref); its partner
                            # mult_from_attr is guarded just above. A non-positive divisor is REJECTED:
                            # the interpreter reads it as "no divisor" and multiplies linearly, so
                            # accepting it would ship a stage that looks stepped and is not.
                            msd = stage.get("mult_step_divisor")
                            if msd is not None:
                                if not _is_finite_number(msd) or msd <= 0:
                                    _vthrow(
                                        f"{where}: rate_stages[{ri}].mult_step_divisor must be a positive finite number."
                                    )
                                if mfa is None:
                                    # A divisor with nothing to divide is inert -- absentMeansOne makes the
                                    # factor 1 and ceil(1/d) is 1. Catch the orphan at save, not at runtime.
                                    _vthrow(
                                        f"{where}: rate_stages[{ri}].mult_step_divisor needs a "
                                        "'mult_from_attr' to step; on its own it does nothing."
                                    )
                    q = s.get("qty")
                    if q is not None and not (
                        _is_finite_number(q)
                        or (isinstance(q, dict) and ("from_attr" in q or "from_fit" in q or "if_attr" in q))
                    ):
                        _vthrow(f"{where}: component_ref qty must be a number or a from_attr/from_fit/if_attr object.")
                    # GUARD WHAT IS READ (2026-09-10). Until now the three qty sources were shape-checked
                    # (the key exists) and never RESOLVED, so a typo passed at save and failed at run time
                    # -- and not all failures are loud:
                    #   * `from_attr`: `Number(selected[x])` is NaN -> "quantity not provided", honest no_match;
                    #   * `if_attr`: `selected[k] === val` is simply FALSE -> the `else` branch, which is 0 in
                    #     every shipped use -> THE ROW PRICES WITHOUT THE COMPONENT, SILENTLY. Not a refusal,
                    #     not a warning: a total that looks finished and is short. This is the one that
                    #     matters most, and the reason the whole family is closed at save rather than run;
                    #   * `from_fit`: `ctx[x]` undefined -> "quantity not provided". It names a COMPUTED bind,
                    #     never an attribute (see `ctx_binds` above) -- a plain `_ref` here would refuse all
                    #     nine shipped uses, so it is checked against the binds declared earlier in this
                    #     pipeline instead.
                    if isinstance(q, dict):
                        if "from_attr" in q:
                            if not isinstance(q["from_attr"], str) or not q["from_attr"]:
                                _vthrow(f"{where}: component_ref qty.from_attr must be an attribute id.")
                            _ref_or_map(q["from_attr"], f"{where} (qty.from_attr)")
                        if "if_attr" in q:
                            ia = q["if_attr"]
                            if not isinstance(ia, dict) or not ia:
                                _vthrow(f"{where}: component_ref qty.if_attr must be a non-empty object of attribute = value.")
                            for ik, iv in ia.items():
                                if isinstance(iv, (dict, list)):
                                    _vthrow(
                                        f"{where}: component_ref qty.if_attr['{ik}'] must be an exact value "
                                        "(attribute = value); range/in predicates are not executable."
                                    )
                                _ref_or_map(ik, f"{where} (qty.if_attr)")
                            for branch in ("then", "else"):
                                if not _is_finite_number(q.get(branch)):
                                    _vthrow(f"{where}: component_ref qty.if_attr needs a finite '{branch}' quantity.")
                        if "from_fit" in q:
                            ff_key = q["from_fit"]
                            if not isinstance(ff_key, str) or not ff_key:
                                _vthrow(f"{where}: component_ref qty.from_fit must name a computed bind.")
                            if ff_key not in ctx_binds:
                                _vthrow(
                                    f"{where}: component_ref qty.from_fit '{ff_key}' names no computed bind "
                                    f"declared by an earlier step of this pipeline (declared so far: "
                                    f"{', '.join(sorted(ctx_binds)) or 'none'}) -- the quantity would read as "
                                    f"'not provided' on every row."
                                )
                    # EA-4a-r: none_skips (bool) -> a ref @attr resolving to "None" makes this an explicit zero.
                    if "none_skips" in s and not isinstance(s.get("none_skips"), bool):
                        _vthrow(f"{where}: component_ref none_skips must be true/false.")
                ref = s.get("ref")
                if not isinstance(ref, dict) or not isinstance(ref.get("kind"), str) or not ref.get("kind"):
                    _vthrow(f"{where}: component_ref needs ref.kind (a string).")
                ref_attrs = ref.get("attributes")
                if ref_attrs is not None:
                    if not isinstance(ref_attrs, dict):
                        _vthrow(f"{where}: component_ref ref.attributes must be an object of attribute = value.")
                    for ak, av in ref_attrs.items():
                        if isinstance(av, (dict, list)):
                            _vthrow(f"{where}: component_ref ref.attributes['{ak}'] must be an exact value.")
                if s.get("params") is not None:
                    _validate_params(s.get("params"), where)
                conds = s.get("conditions")
                if conds is not None:
                    if not isinstance(conds, list):
                        _vthrow(f"{where}: component_ref conditions must be a list.")
                    for ci, c in enumerate(conds):
                        if not isinstance(c, dict):
                            _vthrow(f"{where} condition {ci}: must be an object.")
                        when = c.get("when")
                        if not isinstance(when, dict) or not when:
                            _vthrow(f"{where} condition {ci}: 'when' must be a non-empty object of attribute = value.")
                        for wk, wv in when.items():
                            if isinstance(wv, (dict, list)):
                                _vthrow(
                                    f"{where} condition {ci}: predicate '{wk}' must be an exact value "
                                    "(attribute = value); range/in predicates are not executable."
                                )
                            _ref(wk, f"{where} condition {ci}")
                        _validate_params(c.get("params"), f"{where} condition {ci}")
            elif st == "component_band":
                for key in ("name", "band_on", "formula"):
                    if not isinstance(s.get(key), str) or not s.get(key):
                        _vthrow(f"{where}: component_band needs a string '{key}'.")
                _ref(s["band_on"], f"{where} (band_on)")
                bands = s.get("bands")
                if not isinstance(bands, list) or not bands:
                    _vthrow(f"{where}: component_band needs a non-empty bands list.")
                for bi, b in enumerate(bands):
                    if not isinstance(b, dict):
                        _vthrow(f"{where} band {bi}: must be an object.")
                    if not isinstance(b.get("when"), str) or not _BAND_WHEN_RE.match(b["when"].strip()):
                        _vthrow(f"{where} band {bi}: 'when' must be a comparator like '<35' or '>=35'.")
                    if not isinstance(b.get("target"), str) or not b.get("target"):
                        _vthrow(f"{where} band {bi}: needs a string 'target'.")
                _validate_params(s.get("params"), where)
            elif st == "sum_components":
                if not isinstance(s.get("result"), str) or not s.get("result"):
                    _vthrow(f"{where}: sum_components needs a string 'result'.")
                ctx_binds.add(s["result"])
            elif st == "install_as_ratio":
                if not isinstance(s.get("result"), str) or not s.get("result"):
                    _vthrow(f"{where}: install_as_ratio needs a string 'result'.")
                params = s.get("params")
                # SLICE 12b(A): the ratio may come from a Pricing Input instead of a literal -- exactly
                # one of the two, for the same reason the rate-stage check says it: a migrated step has
                # no literal BY DESIGN, because leaving one is how the input silently does nothing.
                if not isinstance(params, dict):
                    _vthrow(f"{where}: install_as_ratio needs a params object.")
                _has_lit = _is_finite_number(params.get("ratio"))
                _has_ctx = isinstance(params.get("ratio_from_ctx"), str) and params["ratio_from_ctx"].strip()
                if not _has_lit and not _has_ctx:
                    _vthrow(
                        f"{where}: install_as_ratio needs params.ratio (a finite number) or "
                        "params.ratio_from_ctx naming a pricing input."
                    )
                ctx_binds.add(s["result"])
            elif st == "circuit_fit":
                # EA-4a: sizes the conduit + counts circuits. params.wire_specs reference attribute ids
                # (each a [core_attr, thickness_attr] pair) -> the reference guard covers them; length_attr
                # + conduit_type_attr likewise. sizes/usable are finite-number tables (structure, not attrs).
                p = s.get("params")
                if not isinstance(p, dict):
                    _vthrow(f"{where}: circuit_fit needs a params object.")
                if not isinstance(p.get("sizes"), list) or not all(_is_finite_number(x) for x in p.get("sizes") or []):
                    _vthrow(f"{where}: circuit_fit params.sizes must be a list of finite numbers.")
                # ELR-3a: `usable_from_ctx` stands IN PLACE OF `usable` (shape checked by _validate_assembly_ctx_arms,
                # one key per size); otherwise the literal table is required exactly as before.
                if "usable_from_ctx" in p:
                    for ct, keys in p["usable_from_ctx"].items():
                        if len(keys) != len(p.get("sizes") or []):
                            _vthrow(
                                f"{where}: circuit_fit usable_from_ctx['{ct}'] names {len(keys)} input(s) for "
                                f"{len(p.get('sizes') or [])} size(s) -- one per size."
                            )
                else:
                    if not isinstance(p.get("usable"), dict):
                        _vthrow(f"{where}: circuit_fit params.usable must be an object of conduit_type -> fractions.")
                    for ct, fracs in p["usable"].items():
                        if not isinstance(fracs, list) or not all(_is_finite_number(x) for x in fracs):
                            _vthrow(f"{where}: circuit_fit usable['{ct}'] must be a list of finite numbers.")
                specs = p.get("wire_specs")
                if not isinstance(specs, list) or not specs:
                    _vthrow(f"{where}: circuit_fit needs a non-empty wire_specs list.")
                for wi, pair in enumerate(specs):
                    # point_wiring RUNS: an OPTIONAL third element names a parallel-runs attribute
                    # (conduit sizing becomes cores x runs). 2 stays valid -- every pre-existing config
                    # uses it and absence means 1 at runtime.
                    if (
                        not isinstance(pair, list)
                        or len(pair) not in (2, 3)
                        or not all(isinstance(x, str) and x for x in pair)
                    ):
                        _vthrow(
                            f"{where}: circuit_fit wire_specs[{wi}] must be a "
                            f"[core_attr, thickness_attr] pair, optionally with a third runs_attr."
                        )
                    for el in pair:
                        _ref(el, f"{where} (wire_specs)")
                for key in ("length_attr", "conduit_type_attr"):
                    if not isinstance(p.get(key), str) or not p.get(key):
                        _vthrow(f"{where}: circuit_fit needs a string '{key}'.")
                    _ref(p[key], f"{where} ({key})")
                if not isinstance(s.get("binds"), list) or not all(isinstance(b, str) and b for b in s.get("binds") or []):
                    _vthrow(f"{where}: circuit_fit needs a 'binds' list of strings.")
                # The three computed values this step writes into the run scope, by the names it declares
                # (an absent list means the interpreter's defaults) -- what a later `qty.from_fit` may read.
                ctx_binds.update(s.get("binds") or ["fitted_size", "circuits", "conduit_qty"])
                # EA-4a-r: optional_wire_when_none names the thickness attr of an OPTIONAL wire (omitted from
                # the dia when it is "None"). Reference-guard it like the other attr keys.
                own = p.get("optional_wire_when_none")
                if own is not None:
                    if not isinstance(own, str) or not own:
                        _vthrow(f"{where}: circuit_fit optional_wire_when_none must be an attribute id.")
                    _ref(own, f"{where} (optional_wire_when_none)")
                # PW-CONDUIT-OPTIONAL `absent_when: {attr, equals}` -- positive absence for the WHOLE conduit
                # (every bind takes the "None" sentinel, the rest of the row still prices). The SAME shape as
                # catalog_fit's, which v63 reference-guarded; this one was not (2026-09-10). Unguarded, a
                # typo'd `attr` reads `selected[undefined] === equals` as FALSE on every row, so the absence
                # never fires and a row that said it has no conduit is sized and priced for one -- silently.
                aw = p.get("absent_when")
                if aw is not None:
                    if not isinstance(aw, dict) or not isinstance(aw.get("attr"), str) or not aw.get("attr") or "equals" not in aw:
                        _vthrow(f"{where}: circuit_fit absent_when must be {{attr, equals}}.")
                    _ref_or_map(aw["attr"], f"{where} (absent_when.attr)")
            elif st == "module_fit":
                # SLICE 2. params.terms is the PARAMETERISED weighted sum (one term per quantity slot;
                # weights AND attribute ids are config, so the same step serves switches_sockets' TWO
                # socket slots and point_wiring's one). params.ladders each name a CATALOG family --
                # there is deliberately no size list to validate, because the ladder is derived from
                # the master rows, never from params. Every attribute id is _ref-guarded.
                p = s.get("params")
                if not isinstance(p, dict):
                    _vthrow(f"{where}: module_fit needs a params object.")
                terms = p.get("terms")
                if not isinstance(terms, list) or not terms:
                    _vthrow(f"{where}: module_fit needs a non-empty params.terms list.")
                for ti, t in enumerate(terms):
                    if not isinstance(t, dict):
                        _vthrow(f"{where}: module_fit terms[{ti}] must be an object.")
                    tattr = t.get("attr")
                    if not isinstance(tattr, str) or not tattr:
                        _vthrow(f"{where}: module_fit terms[{ti}] needs an 'attr' (an attribute id).")
                    _ref(tattr, f"{where} (terms[{ti}].attr)")
                    if not _is_finite_number(t.get("weight")):
                        _vthrow(f"{where}: module_fit terms[{ti}] needs a finite 'weight'.")
                    nw = t.get("none_when")
                    if nw is not None:
                        if not isinstance(nw, str) or not nw:
                            _vthrow(f"{where}: module_fit terms[{ti}].none_when must be an attribute id.")
                        _ref(nw, f"{where} (terms[{ti}].none_when)")
                ladders = p.get("ladders")
                if not isinstance(ladders, list) or not ladders:
                    _vthrow(f"{where}: module_fit needs a non-empty params.ladders list.")
                binds = set()
                for li, lad in enumerate(ladders):
                    if not isinstance(lad, dict):
                        _vthrow(f"{where}: module_fit ladders[{li}] must be an object.")
                    for key in ("kind", "bind"):
                        if not isinstance(lad.get(key), str) or not lad.get(key):
                            _vthrow(f"{where}: module_fit ladders[{li}] needs a string '{key}'.")
                    if lad["bind"] in binds:
                        _vthrow(f"{where}: module_fit ladders[{li}] repeats the bind '{lad['bind']}'.")
                    binds.add(lad["bind"])
                    lw = lad.get("where")
                    if lw is not None:
                        if not isinstance(lw, dict):
                            _vthrow(f"{where}: module_fit ladders[{li}].where must be an object of attribute = value.")
                        for wk, wv in lw.items():
                            if isinstance(wv, (dict, list)):
                                _vthrow(f"{where}: module_fit ladders[{li}].where['{wk}'] must be an exact value.")
                    for key in ("label_attr", "bind_modules"):
                        if lad.get(key) is not None and (not isinstance(lad.get(key), str) or not lad.get(key)):
                            _vthrow(f"{where}: module_fit ladders[{li}].{key}, when present, must be a non-empty string.")
                    if lad.get("bind_modules"):
                        ctx_binds.add(lad["bind_modules"])  # a computed module count, written into the run scope
                    # SLICE 2 part 2: floor_from names an ATTRIBUTE (the stated value this ladder
                    # fills the silence around), so it is REFERENCE-GUARDED like every other
                    # attribute id -- a typo would silently read as "nothing stated" and let the
                    # computed size override a stated plate, which is the one thing the rule forbids.
                    ff = lad.get("floor_from")
                    if ff is not None:
                        if not isinstance(ff, str) or not ff:
                            _vthrow(f"{where}: module_fit ladders[{li}].floor_from must be an attribute id.")
                        _ref(ff, f"{where} (ladders[{li}].floor_from)")
                    on_none = lad.get("on_none")
                    if on_none is not None and on_none not in ("computed", "none"):
                        _vthrow(
                            f"{where}: module_fit ladders[{li}].on_none must be 'computed' or 'none'."
                        )
                    # RULING 1 (owner 2026-08-09): the module COUNT this ladder falls back to when the
                    # computed count is ZERO (the back box's 3). It names a NUMBER, never a catalog
                    # label -- the ladder stays catalog-derived -- so there is no attribute to _ref.
                    # A non-positive value is REJECTED rather than tolerated: the interpreter treats it
                    # as "no fallback declared", so accepting it here would let a typo look configured
                    # while doing nothing at all.
                    ozm = lad.get("on_zero_modules")
                    if ozm is not None and (not _is_finite_number(ozm) or ozm <= 0):
                        _vthrow(
                            f"{where}: module_fit ladders[{li}].on_zero_modules, when present, "
                            "must be a positive finite number (a module count)."
                        )
                    # F-25 SLICE 2 / SLICE 3 (2026-09-08): `on_zero_from` (the stated count on the
                    # zero path) and `pick_from` (the pricer's pick, read on BOTH paths) each NAME AN
                    # ATTRIBUTE, so both are reference-guarded exactly like `floor_from`. The gap this
                    # closes was on the register: an unguarded `on_zero_from` typo read silently as
                    # "nothing stated -> assumed 3M", and an unguarded `pick_from` typo would read as
                    # "nothing picked" and leave the dropdown inert with no error anywhere.
                    for akey in ("on_zero_from", "pick_from"):
                        aval = lad.get(akey)
                        if aval is not None:
                            if not isinstance(aval, str) or not aval:
                                _vthrow(f"{where}: module_fit ladders[{li}].{akey} must be an attribute id.")
                            _ref(aval, f"{where} (ladders[{li}].{akey})")
                blanks = p.get("blanks")
                if blanks is not None:
                    if not isinstance(blanks, dict):
                        _vthrow(f"{where}: module_fit blanks must be an object.")
                    for key in ("bind", "from_ladder"):
                        if not isinstance(blanks.get(key), str) or not blanks.get(key):
                            _vthrow(f"{where}: module_fit blanks needs a string '{key}'.")
                    # The arbitrated blank COUNT is written into the run scope under `blanks.bind`
                    # (point_wiring / switches_sockets / popup_boxes read it back as `qty.from_fit`).
                    ctx_binds.add(blanks["bind"])
                    if blanks["from_ladder"] not in binds:
                        # A blank count keyed to a ladder that does not exist would compute nothing --
                        # catch it here rather than as a silent runtime no-compute.
                        _vthrow(
                            f"{where}: module_fit blanks.from_ladder '{blanks['from_ladder']}' "
                            f"names no ladder (declared: {', '.join(sorted(binds))})."
                        )
                    sa = blanks.get("stated_attr")
                    if sa is not None:
                        if not isinstance(sa, str) or not sa:
                            _vthrow(f"{where}: module_fit blanks.stated_attr must be an attribute id.")
                        _ref(sa, f"{where} (blanks.stated_attr)")
                    # THE ARBITRATED QUANTITY. Names the attribute holding the blank count the row
                    # states; module_fit weighs it against the plate's spare capacity. It IS an
                    # attribute id, so it is _ref-guarded -- a typo here would silently stop the step
                    # ever finding a stated value to arbitrate on, which is quieter than a no-compute
                    # and worse (the same reasoning as derive_attribute's result_attr).
                    qa = blanks.get("qty_attr")
                    if qa is not None:
                        if not isinstance(qa, str) or not qa:
                            _vthrow(f"{where}: module_fit blanks.qty_attr must be an attribute id.")
                        _ref(qa, f"{where} (blanks.qty_attr)")
                    # THE ITEM BIND. `bind_item` is a fitLabels KEY, not an attribute id, so it is NOT
                    # _ref-guarded -- exactly like a ladder's `bind`, which names the scope a later
                    # component_ref reads with "@<key>". `item_when_positive` is a CATALOG ITEM NAME.
                    bi = blanks.get("bind_item")
                    iwp = blanks.get("item_when_positive")
                    for key, val in (("bind_item", bi), ("item_when_positive", iwp)):
                        if val is not None and (not isinstance(val, str) or not val):
                            _vthrow(
                                f"{where}: module_fit blanks.{key}, when present, "
                                f"must be a non-empty string."
                            )
                    # BOTH OR NEITHER. A bind_item with no item_when_positive has nothing to bind on a
                    # positive count (the interpreter refuses the row rather than silently pricing
                    # zero); an item_when_positive with no bind_item is dead config that reads as
                    # though it does something. Catch both here rather than at runtime.
                    if (bi is None) != (iwp is None):
                        _vthrow(
                            f"{where}: module_fit blanks needs 'bind_item' and 'item_when_positive' "
                            f"together -- one without the other binds nothing."
                        )
                # INCLUDES-MODULES GATE (owner rulings 2026-09-10). `include_when: {attr, equals}` names
                # the attribute that says whether the modules are in the price at all (popup_boxes'
                # `has_modules` / "Yes"). Three guards, each closing a SILENT failure:
                #   * `attr` is `_ref`-guarded like `floor_from` / `pick_from` -- a typo would otherwise
                #     read every row as "blank" and refuse the whole category with no error anywhere;
                #   * `equals` must be one of the attribute's declared `values` when it carries a list --
                #     an `equals: "yes"` typo would otherwise EXCLUDE every Yes row (the switch reads
                #     "not equal" as No), a wrong price that looks finished;
                #   * every term must carry `none_when` -- the gate excludes a term THROUGH its item bind,
                #     so a term without one could not be excluded and would price under No, silently.
                # NOTE: since 2026-09-10 the loader (`services/boq_rate_master/loader.py`) runs this
                # validator on every config it would write, so an asset typo here is refused AT IMPORT
                # (before that, only the api write path and test_92 caught it, after the fact).
                iw = p.get("include_when")
                if iw is not None:
                    if (
                        not isinstance(iw, dict)
                        or not isinstance(iw.get("attr"), str) or not iw.get("attr")
                        or not isinstance(iw.get("equals"), str) or not iw.get("equals")
                    ):
                        _vthrow(
                            f"{where}: module_fit include_when must be an object "
                            f"{{attr: <attribute id>, equals: <one of its values>}}."
                        )
                    _ref(iw["attr"], f"{where} (include_when.attr)")
                    gate_def = next((d for d in defs if isinstance(d, dict) and d.get("id") == iw["attr"]), None)
                    gate_values = gate_def.get("values") if isinstance(gate_def, dict) else None
                    if isinstance(gate_values, list) and gate_values and iw["equals"] not in gate_values:
                        _vthrow(
                            f"{where}: module_fit include_when.equals '{iw['equals']}' is not one of "
                            f"'{iw['attr']}' values ({', '.join(str(v) for v in gate_values)}) -- "
                            f"every row would read as excluded."
                        )
                    for ti, t in enumerate(terms):
                        if not t.get("none_when"):
                            _vthrow(
                                f"{where}: module_fit include_when needs every term to carry none_when -- "
                                f"terms[{ti}] ('{t.get('attr')}') has none, so the gate could not exclude it."
                            )
            elif st == "catalog_fit":
                # CONDUIT TRADE SIZE (v63): the step was PASS-THROUGH until a second category adopted it.
                # Every attribute id it names is now _ref-guarded: `bind` / `fit_into` / `fit_from.attr` /
                # `prefer_attr` / `absent_when.attr` and every "@" reference in `where`. An unguarded typo in
                # any of them reads silently as "nothing stated" and the ladder fits nothing -- the whole
                # category refuses with no signal. `size_from.attr` and `label_attr` name CATALOGUE columns,
                # not attributes, and are shape-checked only.
                p = s.get("params")
                if not isinstance(p, dict):
                    _vthrow(f"{where}: catalog_fit needs a params object.")
                for key in ("bind", "kind"):
                    if not isinstance(p.get(key), str) or not p.get(key):
                        _vthrow(f"{where}: catalog_fit needs a non-empty string '{key}'.")
                # `bind` is a LABEL SLOT (fitLabels), read back through "@bind" by a component_ref -- it need
                # not be an attribute (industrial_sockets binds `paired_mcb`), so it is shape-checked only.
                # A "@" reference may ALSO resolve to a `map_attribute` TARGET written into the selection
                # earlier in the pipeline (industrial_sockets' `@mcb_pole` / `@mcb_curve`), so a name that is
                # a map target in THIS config is legal without a definition; everything else must be one.
                # `_ref_or_map` (and its `map_targets`) is now defined ONCE above the pipelines loop
                # (2026-09-10) and shared with the component_ref qty and circuit_fit absent_when reads.
                ff = p.get("fit_from")
                if not isinstance(ff, dict) or not isinstance(ff.get("attr"), str) or not ff.get("attr"):
                    _vthrow(f"{where}: catalog_fit needs fit_from {{attr}} naming the attribute whose stated value is fitted.")
                _ref_or_map(ff["attr"], f"{where} (fit_from.attr)")
                for key in ("fit_into", "prefer_attr"):
                    if p.get(key) is not None:
                        if not isinstance(p.get(key), str) or not p.get(key):
                            _vthrow(f"{where}: catalog_fit {key}, when present, must be an attribute id.")
                        _ref_or_map(p[key], f"{where} ({key})")
                sf = p.get("size_from")
                if sf is not None and (not isinstance(sf, dict) or not isinstance(sf.get("attr"), str) or not sf.get("attr")):
                    _vthrow(f"{where}: catalog_fit size_from, when present, must be {{attr}} naming a catalogue column.")
                if p.get("label_attr") is not None and (not isinstance(p.get("label_attr"), str) or not p.get("label_attr")):
                    _vthrow(f"{where}: catalog_fit label_attr, when present, must be a non-empty string.")
                aw = p.get("absent_when")
                if aw is not None:
                    if not isinstance(aw, dict) or not isinstance(aw.get("attr"), str) or not aw.get("attr") or "equals" not in aw:
                        _vthrow(f"{where}: catalog_fit absent_when must be {{attr, equals}}.")
                    _ref_or_map(aw["attr"], f"{where} (absent_when.attr)")
                cw = p.get("where")
                if cw is not None:
                    if not isinstance(cw, dict):
                        _vthrow(f"{where}: catalog_fit where must be an object of catalogue column = value or \"@attribute\".")
                    for wk, wv in cw.items():
                        for member in (wv if isinstance(wv, list) else [wv]):
                            if isinstance(member, str) and member.startswith("@"):
                                if len(member) < 2:
                                    _vthrow(f"{where}: catalog_fit where['{wk}'] carries an empty \"@\" reference.")
                                _ref_or_map(member[1:], f"{where} (where['{wk}'])")
                if p.get("direction") is not None and p.get("direction") not in ("up", "down"):
                    _vthrow(f"{where}: catalog_fit direction must be 'up' or 'down'.")
                if p.get("on_miss") is not None and (not isinstance(p.get("on_miss"), str) or not p.get("on_miss")):
                    _vthrow(f"{where}: catalog_fit on_miss, when present, must be a non-empty string.")
            elif st == "derive_attribute":
                # CIRCUIT LENGTH part 1. params.terms binds formula identifiers to ATTRIBUTE ids and
                # params.constants holds the rule's fixed numbers -- so the formula, its inputs AND its
                # target are all config, never hardcoded (the module_fit terms precedent). EVERY
                # attribute id here is _ref-guarded, result_attr included: an unguarded typo in the
                # target would silently stop the step ever finding a stated value to defer to.
                p = s.get("params")
                if not isinstance(p, dict):
                    _vthrow(f"{where}: derive_attribute needs a params object.")
                ra = p.get("result_attr")
                if not isinstance(ra, str) or not ra:
                    _vthrow(f"{where}: derive_attribute needs a string 'result_attr' (an attribute id).")
                _ref(ra, f"{where} (result_attr)")
                if not isinstance(p.get("formula"), str) or not p.get("formula"):
                    _vthrow(f"{where}: derive_attribute needs a non-empty string 'formula'.")
                terms = p.get("terms")
                if not isinstance(terms, list) or not terms:
                    _vthrow(f"{where}: derive_attribute needs a non-empty params.terms list.")
                idents = set()
                for ti, t in enumerate(terms):
                    if not isinstance(t, dict):
                        _vthrow(f"{where}: derive_attribute terms[{ti}] must be an object.")
                    for key in ("ident", "attr"):
                        if not isinstance(t.get(key), str) or not t.get(key):
                            _vthrow(f"{where}: derive_attribute terms[{ti}] needs a string '{key}'.")
                    if t["ident"] in idents:
                        # Two terms binding the SAME identifier means one silently wins -- so the
                        # formula would read an input the author did not choose.
                        _vthrow(f"{where}: derive_attribute terms[{ti}] repeats the ident '{t['ident']}'.")
                    idents.add(t["ident"])
                    _ref(t["attr"], f"{where} (terms[{ti}].attr)")
                consts = p.get("constants")
                if consts is not None:
                    if not isinstance(consts, dict):
                        _vthrow(f"{where}: derive_attribute constants must be an object.")
                    for ck, cv in consts.items():
                        if ck in idents:
                            # A constant sharing a term's identifier makes the formula ambiguous.
                            _vthrow(
                                f"{where}: derive_attribute constant '{ck}' collides with a term ident."
                            )
                        if not _is_finite_number(cv):
                            _vthrow(f"{where}: derive_attribute constant '{ck}' must be a finite number.")
                unit = p.get("unit")
                if unit is not None and (not isinstance(unit, str) or not unit):
                    _vthrow(f"{where}: derive_attribute unit, when present, must be a non-empty string.")

    # REFERENCE GUARD: every attr a pipeline references must be defined (names where each is used) ----
    missing = {a: locs for a, locs in referenced.items() if a not in def_ids}
    if missing:
        parts = [f"'{a}' (referenced by {', '.join(locs)})" for a, locs in sorted(missing.items())]
        _vthrow(
            "These attributes are referenced by a pipeline but not defined: "
            + "; ".join(parts)
            + ". Add the definition, or remove the references first."
        )

    # goldens (optional) ---------------------------------------------------------------------
    goldens = cfg.get("goldens")
    if goldens is not None:
        if not isinstance(goldens, list):
            _vthrow("goldens must be a list.")
        for gi, g in enumerate(goldens):
            if not isinstance(g, dict):
                _vthrow(f"goldens[{gi}] must be an object.")
            if not isinstance(g.get("attrs"), dict) or not g.get("attrs"):
                _vthrow(f"goldens[{gi}] needs a non-empty attrs object.")
            expect = g.get("expect")
            if not isinstance(expect, dict) or not expect:
                _vthrow(f"goldens[{gi}] needs a non-empty expect object.")
            for epid, emap in expect.items():
                if epid not in pipelines:
                    _vthrow(f"goldens[{gi}] expects unknown pipeline '{epid}'.")
                if not isinstance(emap, dict) or not emap:
                    _vthrow(f"goldens[{gi}] expect['{epid}'] must be a non-empty object.")
                for ek, ev in emap.items():
                    if not _is_finite_number(ev):
                        _vthrow(f"goldens[{gi}] expect['{epid}']['{ek}'] must be a finite number.")

    return referenced


# -- SLICE 12a: DERIVED COSTS -- declared, GENERATED AT MINT, never hand-authored -----------------
# Owner ruling I-2 (2026-09-26): "those formula should be preserved even in our system so that if we
# make change to the base row the change gets reflected on all other rows. any tab which has this
# prpety must ensure it."
#
# A DERIVED cost cell is one whose value comes from ANOTHER CATALOGUE ROW. `derived_rates` records
# that, per (item_uid, rate_key), as a LIST of terms summed:  base_value * multiplier + constant.
# A LIST, not a single base, because one cell can read two rows and one ROW can read two rows in two
# different columns (Insulation rows 78-105 read `I` from one row and `K` from another).
#
# THE DECLARATION IS DESCRIPTIVE, NEVER AUTHORITATIVE. The price still comes from the pipeline, as it
# always did; `derived_rates` exists so the rate file, the Rate Master screen and the upload refusal
# can tell the truth about it. If the two ever disagree the PIPELINE wins and the mint is wrong --
# which is exactly why the mint GENERATES it (`derived_rates_from_pipelines`) instead of an author
# writing it by hand.
#
# THE BOUNDARY IS A STEP TYPE, NOT A JUDGEMENT, AND THAT IS THE WHOLE POINT. A cell is derived only
# when a pipeline OVERWRITES A STORED RATE KEY OF THE MATCHED ROW with a value that entered through a
# `component_ref` (which reads a rate key off a DIFFERENT row). Measured over every pipeline of every
# config in both live assets at c4e45891:
#   * HVAC: 64 pipelines; 62 write a stored rate key; exactly 2 of those carry a `component_ref`
#     (cross-talk / count) -> 12 declared cells. The other 60 scale the MATCHED ROW'S OWN cost by a
#     unit conversion and MUST stay editable; they carry no `component_ref`, so they cannot be
#     declared. That is the 60-pipeline trap, closed structurally rather than by care.
#   * Electrical: 28 pipelines; 14 of them DO carry a `component_ref` -- and NOT ONE writes a
#     `result` that is a stored rate key. Its component_refs build an ASSEMBLY total (`supply`,
#     `install`, `bcs_supply`), and no item stores a key by any of those names. So no rule of any
#     strictness can declare an Electrical cell, and Electrical's rates are unchanged by
#     construction, not by a gate someone could later remove.
#
# A category with NO pipelines (slice 12a's `hvac_insulation`) cannot be generated from pipelines at
# all -- there is nothing to read. Its declaration is generated at mint FROM THE SOURCE WORKBOOK'S
# OWN FORMULAS, and the invariants below (flattened, acyclic, no `from` pointing at a derived cell)
# are enforced HERE, so both generators are held to exactly the same contract.
DERIVED_RATES_KEY = "derived_rates"
RATE_COMPOSITION_KEY = "rate_composition"
COLUMN_ORDER_KEY = "column_order"
COLUMN_ORDER_SIDES = ("attributes", "rates")
_DERIVED_TERM_KEYS = {"from", "multiplier", "constant"}
_DERIVED_FROM_KEYS = {"item_uid", "rate_key"}
# The step types whose value flows target -> result (or in place, when there is no result).
_FLOW_STEPS = ("scale", "roundup", "rounddown", "round", "apply_effective_multiplier",
               "install_as_ratio")
_CTX_PARAM_SUFFIX = "_from_ctx"


def derived_cells(cfg):
    """{(item_uid, rate_key): [term, ...]} for a config. {} when the config declares nothing -- which
    is every config that shipped before slice 12a, so every reader degrades to today's behaviour."""
    out = {}
    dr = (cfg or {}).get(DERIVED_RATES_KEY) or {}
    if not isinstance(dr, dict):
        return out
    for uid, keys in dr.items():
        if not isinstance(keys, dict):
            continue
        for rate_key, terms in keys.items():
            if isinstance(terms, list) and terms:
                out[(uid, rate_key)] = terms
    return out


def is_derived_cell(cfg, item_uid, rate_key):
    """Is this (item, rate key) DECLARED derived? PURE, and the ONE predicate every reader keys on."""
    return (item_uid, rate_key) in derived_cells(cfg)


class DerivedRateError(Exception):
    """A declaration that cannot be computed: a missing base row, a missing base value, a cycle.

    Its own class, NOT `frappe.ValidationError`, because every caller must decide deliberately how
    loud to be -- the mint aborts, a write path refuses the write. What none of them may do is
    continue with a stale number, which is the defect this whole mechanism exists to remove.
    """


def recompute_derived_values(configs, items_by_uid):
    """SLICE 12a-FIX (owner R1 / R5) -- RECALCULATE ON SAVE. PURE: no frappe, no DB, no I/O.

    `{(item_uid, rate_key): value}` -- what every DECLARED derived cell of every given config
    SHOULD hold, computed from its base row's CURRENT value:

        value = sum over terms of (base row's rate_key value * multiplier + constant)

    ⚠️ THIS IS THE HALF SLICE 12a DID NOT BUILD. 12a recorded the links, marked the cells and
    refused an edit to them; nothing recomputed them, so a base-row edit moved ONE row and the
    dependants silently kept a stale number WHILE THEIR FORMULA COLUMN NAMED THE ROW THEY NO LONGER
    followed. The live round trip of 2026-09-30 measured exactly that: 143 -> 150 on the base,
    five dependants unchanged, the file still reading "insulation 143 <- derived from ...".

    `configs` is an iterable of config dicts (a discipline's active configs); `items_by_uid` maps
    item_uid -> a dict carrying "rates". The caller supplies the state it is ABOUT TO WRITE, so the
    answer describes the post-write catalogue, never the pre-write one.

    ⚠️ COMPUTED IN CHAIN ORDER (Kahn), so a dependant whose base is itself derived reads the base's
    NEW value and not its stored one. Today `_validate_derived_rates` enforces FLATTENED
    declarations (owner I-4), so every chain is one hop and the ordering is a no-op -- it is here
    because the ordering is what makes the rule true rather than accidentally true, and because a
    future unflattened declaration must not quietly compute against a stale intermediate.

    RAISES `DerivedRateError` -- never returns a partial answer -- when a base row is absent, when
    the base row carries no value for the named rate key, or when the declarations form a cycle.
    A declaration that cannot be computed is a defect in the catalogue, not a cell to skip.
    """
    cells = {}
    for cfg in configs or []:
        cells.update(derived_cells(cfg))
    if not cells:
        return {}

    # (1) every base a declaration names must exist and carry a number.
    for (uid, rate_key), terms in sorted(cells.items()):
        for term in terms:
            src = term.get("from") or {}
            b_uid, b_key = src.get("item_uid"), src.get("rate_key")
            base = items_by_uid.get(b_uid)
            if base is None:
                raise DerivedRateError(
                    "%s/%s is derived from item %s, which is not an active item of this discipline."
                    % (uid, rate_key, b_uid)
                )
            if not _is_finite_number((base.get("rates") or {}).get(b_key)):
                raise DerivedRateError(
                    "%s/%s is derived from %s/%s, which carries no number."
                    % (uid, rate_key, b_uid, b_key)
                )

    # (2) chain order. An edge runs base cell -> dependent cell; only edges BETWEEN declared cells
    #     constrain the order, because a typed base never changes while this runs.
    deps = {c: set() for c in cells}
    for cell, terms in cells.items():
        for term in terms:
            src = term["from"]
            base_cell = (src["item_uid"], src["rate_key"])
            if base_cell in cells:
                deps[cell].add(base_cell)
    order, ready = [], sorted(c for c, d in deps.items() if not d)
    remaining = {c: set(d) for c, d in deps.items()}
    while ready:
        cell = ready.pop(0)
        order.append(cell)
        for other, d in sorted(remaining.items()):
            if cell in d:
                d.discard(cell)
                if not d and other not in order and other not in ready:
                    ready.append(other)
        remaining.pop(cell, None)
    if len(order) != len(cells):
        stuck = sorted(c for c in cells if c not in order)
        raise DerivedRateError(
            "derived_rates contains a cycle -- these cells cannot be ordered: %s"
            % ", ".join("%s/%s" % c for c in stuck[:6])
        )

    # (3) compute, newest value first. A computed cell feeds the next one through `computed`.
    computed = {}
    for cell in order:
        total = 0.0
        for term in cells[cell]:
            src = term["from"]
            base_cell = (src["item_uid"], src["rate_key"])
            if base_cell in computed:
                base_value = computed[base_cell]
            else:
                base_value = (items_by_uid[src["item_uid"]].get("rates") or {})[src["rate_key"]]
            total += float(base_value) * float(term.get("multiplier", 1.0)) \
                + float(term.get("constant", 0.0))
        computed[cell] = total
    return computed


def derived_rate_updates(configs, items_by_uid, tolerance=1e-9):
    """`{item_uid: {rate_key: value}}` -- ONLY the STORED derived cells whose value is out of step.

    The write paths' entry point: it answers "what must I write?", so a path that changed nothing a
    declaration reads writes nothing at all (acceptance item 13). The tolerance is the float-noise
    guard `_same_rate` already uses on the upload comparison, for the same reason -- a 6-decimal
    mint figure re-derived in binary is not an edit.

    ⚠️⚠️ AN ABSENT CELL IS ABSENT BY DESIGN AND IS NEVER WRITTEN. `derived_rates` serves TWO
    populations and they need opposite treatment:

      * Insulation's 228 cells STORE a figure (the mint copied it) and nothing recomputed it -- those
        are what this mechanism exists to bring back in step.
      * ADP's 12 cross-talk cells store NOTHING AT ALL. Their pipeline fetches the base row's rate at
        price time through a `component_ref`, so they are already live, and the declaration merely
        DESCRIBES that. Writing a value into one would turn a live link into a frozen copy -- the
        exact defect being removed -- and it would change ADP.

    ⚠️ THIS IS NOT A THEORETICAL GUARD. Without it, the first Phase-0 upload wrote
    `cost_supply 1600` and `cost_install 500` onto all six ADP cross-talk rows, which v14 stores with
    markups only: 6 unintended ADP writes from an Insulation upload, reported as
    `derived_recomputed=11` where five were expected. The rows were repaired from their superseded
    predecessors and re-verified byte-equal to v14.

    ⚠️ THE DISCRIMINATOR IS "IS IT STORED", NEVER A CATEGORY NAME (the HV-10 rule). A future category
    whose pipeline computes a declared cell is protected by the same line, with no edit here.
    """
    out = {}
    for (uid, rate_key), value in recompute_derived_values(configs, items_by_uid).items():
        stored = (items_by_uid.get(uid, {}).get("rates") or {}).get(rate_key)
        if not _is_finite_number(stored):
            continue                      # absent by design -- the pipeline supplies it; never write
        if abs(float(stored) - value) <= tolerance * max(1.0, abs(float(stored)), abs(value)):
            continue                      # already in step
        out.setdefault(uid, {})[rate_key] = value
    return out


def _validate_derived_rates(cfg):
    """The shape of `derived_rates`, plus the two invariants that make a declaration trustworthy: it
    is FLATTENED (no `from` points at a cell that is itself declared derived -- owner I-4, "flatten to
    the base") and therefore ACYCLIC. ABSENT => nothing to check, byte-identical to before."""
    if DERIVED_RATES_KEY not in cfg:
        return
    dr = cfg.get(DERIVED_RATES_KEY)
    if not isinstance(dr, dict):
        _vthrow("derived_rates must be an object of item_uid -> rate_key -> [terms].")
    declared = set()
    for uid, keys in dr.items():
        if not isinstance(uid, str) or not uid.strip():
            _vthrow("derived_rates: every key must be a non-empty item_uid.")
        if not isinstance(keys, dict) or not keys:
            _vthrow("derived_rates['%s'] must be a non-empty object of rate_key -> [terms]." % uid)
        for rate_key, terms in keys.items():
            if not isinstance(rate_key, str) or not rate_key.strip():
                _vthrow("derived_rates['%s']: every rate key must be a non-empty string." % uid)
            if not isinstance(terms, list) or not terms:
                _vthrow("derived_rates['%s']['%s'] must be a non-empty list of terms."
                        % (uid, rate_key))
            declared.add((uid, rate_key))
            for ti, term in enumerate(terms):
                where = "derived_rates['%s']['%s'][%d]" % (uid, rate_key, ti)
                if not isinstance(term, dict):
                    _vthrow("%s must be an object." % where)
                unknown = set(term.keys()) - _DERIVED_TERM_KEYS
                if unknown:
                    _vthrow("%s: unknown key(s) %s. Known: %s."
                            % (where, ", ".join(sorted(unknown)),
                               ", ".join(sorted(_DERIVED_TERM_KEYS))))
                src = term.get("from")
                if not isinstance(src, dict):
                    _vthrow("%s needs a `from` object naming the base row." % where)
                unknown_from = set(src.keys()) - _DERIVED_FROM_KEYS
                if unknown_from:
                    _vthrow("%s.from: unknown key(s) %s."
                            % (where, ", ".join(sorted(unknown_from))))
                for k in sorted(_DERIVED_FROM_KEYS):
                    v = src.get(k)
                    if not isinstance(v, str) or not v.strip():
                        _vthrow("%s.from needs a non-empty %s." % (where, k))
                if (src["item_uid"], src["rate_key"]) == (uid, rate_key):
                    _vthrow("%s points at itself -- a cell cannot be derived from itself." % where)
                if not _is_finite_number(term.get("multiplier", 1.0)):
                    _vthrow("%s.multiplier must be a finite number." % where)
                if not _is_finite_number(term.get("constant", 0.0)):
                    _vthrow("%s.constant must be a finite number." % where)
    # FLATTENED, therefore ACYCLIC: no base may itself be a declared derived cell (owner I-4).
    for uid, keys in dr.items():
        for rate_key, terms in keys.items():
            for term in terms:
                src = term["from"]
                if (src["item_uid"], src["rate_key"]) in declared:
                    _vthrow(
                        "derived_rates['%s']['%s'] is derived from %s/%s, which is ITSELF declared "
                        "derived. A declaration must be FLATTENED to the ultimate base (owner I-4)."
                        % (uid, rate_key, src["item_uid"], src["rate_key"])
                    )



def _validate_column_order(cfg):
    """`column_order` -- the category's own PRESENTATION order for the rate file and the screen.

    ⚠️ WHY A SECOND ORDER KEY EXISTS (owner F5, 2026-10-03: "the structure may vary for every
    category ... we have planned to change the structure also for the electrical categories"). The
    order already came from each category's OWN definition -- but the only lever was
    `rate_composition`, which is a PRICING declaration: `csv_exporter._composition_role`, the formula
    renderer and, for a category with no pipelines, the GENERATED `derived_rates` all read it. So
    reordering a file through it reworded the formula row and could move a derivation. This key does
    only the one thing, and nothing else reads it.

    SHAPE: {"attributes": [ids...], "rates": [rate keys...]} -- either side may be omitted, and a
    PARTIAL list is the point: the names it gives LEAD, in the order given, and everything else keeps
    the order it had (a declared `rate_composition` sheet order, else the sorted default). ABSENT is
    byte-identical to before this key existed.

    An ATTRIBUTE id is reference-guarded against the category's own definitions -- a typo there would
    silently order nothing, which is the "validates but never executes" failure. A RATE key cannot be:
    rate keys are not declared anywhere in a config, they are OBSERVED on the items, so a name no item
    carries simply orders nothing (which is the same tolerance `rate_composition.parts` already has,
    and `test_co_01` pins).
    """
    if COLUMN_ORDER_KEY not in cfg:
        return
    spec = cfg.get(COLUMN_ORDER_KEY)
    # ⚠️ PRESENCE, NOT TRUTHINESS: `"column_order": {}` must be REFUSED, not read as absent -- the
    # `or []` lesson from `override_when`. An empty declaration is a mistake, not a no-op.
    if not isinstance(spec, dict) or not spec:
        _vthrow("column_order must be a non-empty object of 'attributes' / 'rates' -> list of names.")
    unknown = sorted(set(spec) - set(COLUMN_ORDER_SIDES))
    if unknown:
        _vthrow("column_order: unknown key(s) %s. Known: %s."
                % (", ".join(unknown), ", ".join(COLUMN_ORDER_SIDES)))
    declared_attrs = {d.get("id") for d in (cfg.get("attribute_definitions") or [])
                      if isinstance(d, dict)}
    for side in COLUMN_ORDER_SIDES:
        if side not in spec:
            continue
        names = spec[side]
        if not isinstance(names, list) or not names:
            _vthrow("column_order['%s'] must be a non-empty list of names." % side)
        seen = set()
        for n in names:
            if not isinstance(n, str) or not n.strip():
                _vthrow("column_order['%s'] must hold non-empty strings." % side)
            if n in seen:
                _vthrow("column_order['%s']: '%s' is listed twice." % (side, n))
            seen.add(n)
            if side == "attributes" and n not in declared_attrs:
                _vthrow("column_order['attributes']: '%s' is not an attribute of this category." % n)



def _validate_rate_composition(cfg):
    """`rate_composition` -- how a category's STORED cost PARTS make up its supply / install cost, so
    the row-level formula columns can show each step's own result (owner I-6). Declared in CONFIG,
    never in code, exactly like `helper_message` / `pending_label` (the HV-10 rule: no category named
    in code). ABSENT => the row-level columns read `typed`, which is every category that shipped
    before slice 12a."""
    if RATE_COMPOSITION_KEY not in cfg:
        return
    comp = cfg.get(RATE_COMPOSITION_KEY)
    if not isinstance(comp, dict) or not comp:
        _vthrow("rate_composition must be a non-empty object of 'supply' / 'install' -> composition.")
    unknown = set(comp.keys()) - {"supply", "install"}
    if unknown:
        _vthrow("rate_composition: unknown side(s) %s. Known: install, supply."
                % ", ".join(sorted(unknown)))
    for side, spec in comp.items():
        if not isinstance(spec, dict):
            _vthrow("rate_composition['%s'] must be an object." % side)
        unknown_k = set(spec.keys()) - {"parts", "wastage_key", "markup_key", "roundup"}
        if unknown_k:
            _vthrow("rate_composition['%s']: unknown key(s) %s."
                    % (side, ", ".join(sorted(unknown_k))))
        parts = spec.get("parts")
        if (not isinstance(parts, list) or not parts
                or not all(isinstance(p, str) and p.strip() for p in parts)):
            _vthrow("rate_composition['%s'].parts must be a non-empty list of rate keys." % side)
        for k in ("wastage_key", "markup_key"):
            if k in spec and (not isinstance(spec[k], str) or not spec[k].strip()):
                _vthrow("rate_composition['%s'].%s must be a non-empty rate key." % (side, k))
        if "roundup" in spec and not isinstance(spec["roundup"], int):
            _vthrow("rate_composition['%s'].roundup must be an integer number of digits." % side)


def _unit_class_of(unit, unit_classes):
    """The unit CLASS a stored `unit` spelling belongs to, or None. Mirrors the interpreter's
    READ-TIME projection (`attributes.unit_class`) -- nothing is stored, the class is resolved."""
    want = (unit or "").strip().lower()
    for cls, spellings in (unit_classes or {}).items():
        for s in spellings or ():
            if want == str(s).strip().lower():
                return cls
    return None


def _pipeline_scopes(cfg):
    """(label, family, unit_class, steps, is_convert) for EVERY pipeline a config carries -- the
    top-level map (Electrical's shape) and the item-list families' per-unit-class and `convert`
    blocks (ADP's shape). A `convert` block RE-POINTS the match onto its `to` class, so the rows it
    prices are that class's rows, which that class's own `units` block already governs."""
    for name, p in (cfg.get("pipelines") or {}).items():
        if isinstance(p, dict):
            yield ("pipelines." + name, None, None, p.get("steps") or [], False)
    pricing = ((cfg.get("list_spec") or {}).get("pricing") or {})
    for fam, fv in (pricing.get("families") or {}).items():
        if not isinstance(fv, dict):
            continue
        for uc, ub in (fv.get("units") or {}).items():
            if not isinstance(ub, dict):
                continue
            for pname, p in (ub.get("pipelines") or {}).items():
                if isinstance(p, dict):
                    yield ("%s/%s/%s" % (fam, uc, pname), fam, uc, p.get("steps") or [], False)
        for from_uc, opts in (fv.get("convert") or {}).items():
            for opt in (opts if isinstance(opts, list) else [opts]):
                if not isinstance(opt, dict):
                    continue
                for pname, p in (opt.get("pipelines") or {}).items():
                    if isinstance(p, dict):
                        yield ("%s/%s->%s/%s" % (fam, from_uc, opt.get("to"), pname),
                               fam, opt.get("to"), p.get("steps") or [], True)


def _tainted_stored_results(steps, stored_keys):
    """{stored rate key: the `component_ref` step that brought another row's value in}.

    THE TAINT: a `component_ref` reads a rate key OFF A DIFFERENT ROW. Its contribution flows through
    `sum_components` into that step's `result`, and onward through the value-carrying steps from
    `target` (or from a `<name>_from_ctx` param) to `result`. A tainted name that is ALSO a rate key
    the matched item STORES is a DERIVED cell -- the pipeline overwrites the row's own stored cost
    with another row's. A `component` step reads the MATCHED row's own key and never taints; a step
    that writes an untainted value over a tainted name CLEARS the taint."""
    tainted = {}          # ctx name -> the component_ref that tainted it
    pending = None        # the component_ref awaiting its sum_components
    out = {}
    for s in steps:
        if not isinstance(s, dict):
            continue
        st = s.get("step")
        if st == "component_ref":
            pending = s
        elif st == "sum_components":
            res = s.get("result")
            if res:
                if pending is not None:
                    tainted[res] = pending
                else:
                    tainted.pop(res, None)
            pending = None
        elif st in _FLOW_STEPS:
            tgt = s.get("target")
            res = s.get("result") or tgt
            src = tainted.get(tgt)
            if src is None:
                for pk, pv in (s.get("params") or {}).items():
                    if pk.endswith(_CTX_PARAM_SUFFIX) and isinstance(pv, str):
                        src = tainted.get(pv)
                        if src is not None:
                            break
            if res:
                if src is not None:
                    tainted[res] = src
                elif res != tgt:
                    tainted.pop(res, None)
        res = s.get("result")
        if res and res in stored_keys and res in tainted:
            out[res] = tainted[res]
    return out


def derived_rates_from_pipelines(cfg, items):
    """THE MINT'S GENERATOR (owner I-2; recon B2.3). PURE.

    Returns `derived_rates` for a config, PROJECTED from the config's own `component_ref` steps onto
    the (item_uid, rate_key) pairs they govern. `items` are the discipline's active master items as
    dicts carrying `item_uid`, `kind`, `unit`, `attributes`, `rates`.

    An author never says which cells are derived: only a `component_ref` that overwrites a STORED
    rate key can produce a declaration, so the row's-own-cost pipelines (60 of ADP's) and the rows the
    pricer never matches cannot be mis-marked. `_validate_derived_rates` enforces flatness whichever
    generator produced the map.

    Raises ValueError when a `component_ref` does not resolve to exactly ONE base row -- the same
    condition the interpreter requires at price time, so a mint cannot declare what pricing cannot do.
    """
    pricing = ((cfg.get("list_spec") or {}).get("pricing") or {})
    unit_classes = pricing.get("unit_classes") or {}
    family_attr = (cfg.get("list_spec") or {}).get("family_attribute_id") or "family"
    kinds = set(cfg.get("item_kinds") or [])
    stored = set()
    for it in items:
        stored.update((it.get("rates") or {}).keys())

    def matches(it, kind, fam, uc, extra):
        if kind and it.get("kind") != kind:
            return False
        if kinds and it.get("kind") not in kinds:
            return False
        attrs = it.get("attributes") or {}
        if fam is not None and attrs.get(family_attr) != fam:
            return False
        if uc is not None and _unit_class_of(it.get("unit"), unit_classes) != uc:
            return False
        for k, v in (extra or {}).items():
            if k in ("kind", "unit_class", family_attr, "family"):
                continue
            if attrs.get(k) != v:
                return False
        return True

    out = {}
    for label, fam, uc, steps, is_convert in _pipeline_scopes(cfg):
        if is_convert:
            continue           # the match is re-pointed onto the `to` class, governed by its own block
        hits = _tainted_stored_results(steps, stored)
        if not hits:
            continue
        priced = [it for it in items if matches(it, None, fam, uc, None)]
        for rate_key, cref in sorted(hits.items()):
            ref = cref.get("ref") or {}
            base_key = cref.get("target") or rate_key
            bases = [it for it in items
                     if matches(it, ref.get("kind"), ref.get(family_attr, ref.get("family")),
                                ref.get("unit_class"), ref)]
            if len(bases) != 1:
                raise ValueError(
                    "%s: the component_ref %r resolves to %d rows, not exactly one -- a derivation "
                    "must name ONE base row." % (label, ref, len(bases))
                )
            base = bases[0]
            for it in priced:
                if it["item_uid"] == base["item_uid"] and rate_key == base_key:
                    continue
                out.setdefault(it["item_uid"], {})[rate_key] = [{
                    "from": {"item_uid": base["item_uid"], "rate_key": base_key},
                    "multiplier": 1.0,
                    "constant": 0.0,
                }]
    return out
