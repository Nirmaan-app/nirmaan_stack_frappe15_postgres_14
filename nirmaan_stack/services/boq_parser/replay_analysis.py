"""Error-analysis tools over a replay_eval data folder: where to look for the next parser fix, and what a change moved.

    # every parsed row with its cell formatting, the reviewer's answer and whether it is scored (one CSV)
    python replay_analysis.py features --data DIR > features.csv
    # paired before/after diff of two `replay_eval.py score --all-rows --rows-out` files, on train rows only:
    # which changed rows the reviewer had corrected (did the change fix them?) and which they had left alone
    python replay_analysis.py diff --data DIR before.csv after.csv

`diff` is the guard the parser climb leaned on: a rule that fixes corrected rows but moves more untouched ones is
net worse, even when the total goes down a little.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))

from nirmaan_stack.services.boq_parser.replay_eval import split_of  # noqa: E402


def _feature_rows(args: tuple[str, dict, str]) -> list[dict]:
    from nirmaan_stack.services.boq_parser import orchestrator, replay_eval
    from nirmaan_stack.services.boq_parser.classifier import _description_columns
    from nirmaan_stack.services.boq_parser.config import MappingConfig, MasterBoqMetadata, SheetConfig
    from nirmaan_stack.services.boq_parser.workbook_repair import repair_in_place

    name, b, data = args
    src = Path(data) / b["workbook"]
    cache_file = Path(data) / "reader_cache" / f"{name}.{replay_eval._reader_fingerprint()}.pkl"
    orchestrator.BoqReader = lambda path: replay_eval._CachingReader(path, cache_file)
    cfgs = [SheetConfig.model_validate({**s["config"], "sheet_name": sn}) for sn, s in b["sheets"].items()]
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, src.name)
        shutil.copy2(src, path)
        try:
            repair_in_place(path)
        except Exception:
            pass
        try:
            parsed = orchestrator.parse_boq(path, MappingConfig(
                project=b["project"] or "", sheets=cfgs,
                master_boq=MasterBoqMetadata(boq_name=b["boq_name"] or "", version=b["version"],
                                             tax_treatment=b["tax_treatment"])))
        except Exception as exc:
            return [{"boq": name, "error": str(exc)[:200]}]
    cfg_by = {c.sheet_name: c for c in cfgs}
    out = []
    for sheet in parsed.sheets:
        cfg = cfg_by[sheet.sheet_name]
        dcols = _description_columns(cfg)
        slcol = next((c for c, cr in cfg.column_role_map.items() if cr.role == "sl_no"), None)
        rr = sheet.resolved_rows
        excel = [r.classified_row.raw_row.row_number for r in rr]
        for i, r in enumerate(rr):
            cr = r.classified_row
            raw = cr.raw_row
            dcell = next((raw.cells.get(c) for c in dcols
                          if raw.cells.get(c) and raw.cells.get(c).value not in (None, "")), None)
            scell = raw.cells.get(slcol) if slcol else None
            nonblank = [c for c in raw.cells.values() if c.value is not None and str(c.value).strip() != ""]
            out.append({
                "boq": name, "sheet": sheet.sheet_name, "excel_row": excel[i],
                "parser_label": cr.classification.value,
                "parser_parent": "" if r.parent_index is None or r.parent_index < 0 else excel[r.parent_index],
                "level": "" if r.level is None else r.level, "sl_no": cr.sl_no_value or "",
                "description": (cr.description or "")[:140].replace("\n", " "), "desc_len": len(cr.description or ""),
                "unit": cr.unit or "", "qty": "" if cr.qty is None else cr.qty,
                "rate": int(any(v for v in (cr.rate_supply, cr.rate_install, cr.rate_combined))),
                "amount": int(bool(cr.amount_total)),
                "desc_bold": int(bool(dcell and dcell.font_bold)), "sl_bold": int(bool(scell and scell.font_bold)),
                "bold_cells": sum(1 for c in nonblank if c.font_bold), "nonblank_cells": len(nonblank),
                "desc_fill": (dcell.fill_color_rgb or "") if dcell else "",
                "desc_merged": (dcell.merged_range or "") if dcell else "",
                "desc_indent": dcell.indent if dcell else 0, "sl_merged": (scell.merged_range or "") if scell else "",
                "cand_score": cr.preamble_candidate_score, "cand_signals": "|".join(cr.preamble_candidate_signals),
                "level_override": "" if cr.preamble_level_override is None else cr.preamble_level_override,
                "merged_into": raw.merged_into_row or "", "warnings": ";".join(cr.warnings)[:100],
            })
    return out


def features(data: Path, workers: int, out) -> None:
    """Write one CSV row per parsed row of every dataset BoQ to `out`: its cells and formatting, the reviewer's
    answer, and whether replay_eval scores it."""
    boqs = json.loads((data / "dataset.json").read_text())
    frozen = {k: set(v) for k, v in json.loads((data / "frozen.json").read_text()).items()}
    w = None
    jobs = [(n, b, str(data)) for n, b in sorted(boqs.items())]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for (name, b, _), res in zip(jobs, pool.map(_feature_rows, jobs, chunksize=1)):
            truth = {(sn, t["excel_row"]): t for sn, s in b["sheets"].items() for t in s["rows"]}
            for row in res:
                if "error" in row:
                    print("ERROR", row, file=sys.stderr)
                    continue
                t = truth.get((row["sheet"], row["excel_row"]))
                sk = f"{name}|{row['sheet']}"
                rk = f"{sk}|{row['excel_row']}"
                row.update({
                    "split": split_of(name, b["project"]), "sheet_skipped": int(sk in frozen["skip_sheets"]),
                    "final_label": t["final_label"] if t else "",
                    "final_parent": ("" if t["final_parent"] is None else t["final_parent"]) if t else "",
                    "stored_label": t["stored_label"] if t else "", "copied": int(t["copied"]) if t else "",
                    "skip": int(t["skip"]) if t else "", "in_truth": int(bool(t)),
                    "label_unseen": int(rk in frozen["unseen_label"]),
                    "parent_unseen": int(rk in frozen["unseen_parent"]),
                })
                if w is None:
                    w = csv.DictWriter(out, fieldnames=list(row))
                    w.writeheader()
                w.writerow(row)


def _parent(v):
    return None if v in ("", "None", None) else int(v)


def paired_diff(boqs: dict, before: list[dict], after: list[dict]) -> Counter:
    """Count train rows whose label or parent changed between two all-rows score files, by whether the reviewer
    corrected the row (stored answer != final) and whether the change moved it toward the final answer."""
    stored = {}
    for name, b in boqs.items():
        if split_of(name, b["project"]) != "train":
            continue
        for sn, s in b["sheets"].items():
            for t in s["rows"]:
                stored[(name, sn, str(t["excel_row"]))] = (t["stored_label"], t["stored_parent"])
    key = lambda r: (r["boq"], r["sheet"], str(r["excel_row"]))  # noqa: E731
    B = {key(r): r for r in before if key(r) in stored}
    c = Counter()
    for r in after:
        k = key(r)
        if k not in B:
            continue
        b, (sl, sp) = B[k], stored[k]
        for kind, gb, ga, st, fin in (
            ("label", b["parser_label"], r["parser_label"], sl, r["final_label"]),
            ("parent", _parent(b["parser_parent"]), _parent(r["parser_parent"]), sp, _parent(r["final_parent"])),
        ):
            if gb == ga:
                continue
            if st != fin:
                c[(kind, "reviewer corrected this row",
                   "now right" if ga == fin else ("was right" if gb == fin else "wrong both ways"))] += 1
            else:
                c[(kind, "reviewer left the stored answer",
                   "now equals it" if ga == fin else ("moved away from it" if gb == fin else "differs both ways"))] += 1
    return c


def main() -> None:
    """Command line: features or diff (see the module docstring)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["features", "diff"])
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("files", nargs="*", type=Path, help="diff: before.csv after.csv")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    if a.cmd == "features":
        features(a.data, a.workers, sys.stdout)
        return
    csv.field_size_limit(sys.maxsize)
    boqs = json.loads((a.data / "dataset.json").read_text())
    before, after = (list(csv.DictReader(open(f))) for f in a.files)
    for k, v in sorted(paired_diff(boqs, before, after).items()):
        print(f"{v:6}  {k[0]:6} | {k[1]:32} | {k[2]}")


if __name__ == "__main__":
    main()
