"""CAT-3b (Electrical v76: the Electrical wording names catalogue values through {{cat:...}} placeholders; the earthing config carries a
top-level `code_targets`; no item changed): a config as v75 held it, for a test that reads a RAW v76 config (the file, or the live row)
and compares it with an older file or with what the read points serve. Test support, no product code (a copy of CAT-1b's
cat1b_undo_support.py idea, driven by the two committed files instead of an edits file, so the 4 lines bcs_derive copies into the cost
pipelines are covered too).

It undoes ONLY v76's declared changes and refuses nothing else silently: each leaf v76 changed goes back to v75's text where the config
holds v76's (a config holding v75's or an older file's texts comes back as it is); the earthing `code_targets` block goes only when
`drop_targets` is set and it is exactly v76's. (The SERVED config never needs this: the fill gives v75's text back, test_cat3b_electrical_v76.)
"""
import copy
import json
import os

_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
_CACHE = {}


def _leaves(n, p=()):
    if isinstance(n, dict):
        for k, v in n.items():
            yield from _leaves(v, p + (k,))
    elif isinstance(n, list):
        for i, v in enumerate(n):
            yield from _leaves(v, p + (i,))
    else:
        yield p, n


def table():
    """{category_id: [(path tuple, v76 text, v75 text)]} and {category_id: v76 code_targets} (read once)."""
    if not _CACHE:
        with open(os.path.join(_DATA, "rate_master_electrical_all_v75.json"), encoding="utf-8") as fh:
            v75 = {c["category_id"]: c for c in json.load(fh)["category_configs"]}
        with open(os.path.join(_DATA, "rate_master_electrical_all_v76.json"), encoding="utf-8") as fh:
            v76 = {c["category_id"]: c for c in json.load(fh)["category_configs"]}
        texts = {}
        for cid, c in v76.items():
            old = dict(_leaves(v75[cid]))
            texts[cid] = [(p, v, old[p]) for p, v in _leaves({k: x for k, x in c.items() if k != "code_targets"})
                          if isinstance(v, str) and "{{" in v and p in old and old[p] != v]
        _CACHE["texts"] = texts
        _CACHE["targets"] = {cid: c["code_targets"] for cid, c in v76.items() if "code_targets" in c}
    return _CACHE["texts"], _CACHE["targets"]


def as_v75(cfg, category_id=None, drop_targets=False):
    """A COPY of `cfg` (one Electrical config) with v76's wording placeholders put back to v75's text, exactly; with `drop_targets`, the
    declared `code_targets` block off too. Configs of other categories / disciplines come back as copies, unchanged."""
    texts, targets = table()
    c = copy.deepcopy(cfg)
    cid = category_id or c.get("category_id")
    if drop_targets and cid in targets and c.get("code_targets") == targets[cid]:
        del c["code_targets"]
    for p, new, old in texts.get(cid, []):
        node = c
        try:
            for k in p[:-1]:
                node = node[k]
            if node[p[-1]] == new:
                node[p[-1]] = old
        except (KeyError, IndexError, TypeError):
            continue
    return c
