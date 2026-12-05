"""Replay the BoQ parser on past production workbooks and score it against the reviewers' final answers.

The yardstick for parser hillclimbing: for every committed sheet whose review rows still hold the committed parse,
the truth is the row type and parent the reviewer committed, keyed by Excel row. The parser is re-run on the
original workbook with the sheet's saved config, and every row whose type or parent differs is a row a reviewer
would have had to fix.

    # laptop: pull truth, configs and workbooks from production (read-only)
    python3 replay_eval.py fetch --data DIR
    # container: replay this checkout's parser and score it
    docker exec -e FRAPPE_STREAM_LOGGING=1 frappe_docker_devcontainer-frappe-1 \
        /workspace/development/frappe-bench/env/bin/python -I <this file> score --data DIR --out result.json

Split is by project (about 70% train, 30% test, by hash), so revisions and renamed copies of one workbook, and one
client's house style, never sit on both sides.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))

DROPPED_SHEETS = {("BOQ-26-00449", "Copy of Sheet1")}
NO_STRUCTURE = {"spacer", "header_repeat"}
BUCKET = "gs://nirmaan-attachments-prod"

SHEETS_SQL = """
COPY (
  SELECT b.name AS boq, b.project, b.boq_name, b.version, b.tax_treatment, b.source_file_url,
         d.sheet_name, d.sheet_config::text AS sheet_config
  FROM "tabBOQs" b
  JOIN "tabBoQ Sheet Draft" d ON d.parent = b.name
  JOIN "tabBoQ Sheet" s ON s.boq = b.name AND s.sheet_name = d.sheet_name AND s.is_current = 1
  WHERE d.last_parsed_at <= s.committed_at AND coalesce(b.origin, '') <> 'template'
    AND EXISTS (SELECT 1 FROM "tabBOQ Nodes" n WHERE n.sheet = s.name AND n.is_current = 1)
  ORDER BY b.name, d.sheet_name
) TO STDOUT WITH CSV HEADER;
"""


def split_of(boq: str, project: str | None) -> str:
    """Train or test, by a hash of the project (the BoQ name when it has none). Revisions of one BoQ share a
    project, so they always land on the same side."""
    key = project or boq
    return "test" if int(hashlib.sha1(key.encode()).hexdigest(), 16) % 10 < 3 else "train"


def row_verdict(t: dict, g: tuple | None, frozen_label: bool | None = None,
                frozen_parent: bool | None = None) -> tuple[bool, bool, bool, bool]:
    """(label_unseen, parent_unseen, label_ok, parent_ok) for one truth row `t` against the replay's
    (label, parent, ...) `g`. An answer the replay now gives differently, where the reviewer left the stored
    answer alone, is unseen: the reviewer never judged the new answer, so it counts as right. `frozen_*` (from
    the baseline) replace the unseen test, so a later change cannot unfreeze a row by matching it."""
    if g is None:
        return False, False, False, False
    if frozen_label is None:
        frozen_label = g[0] != t["stored_label"] and t["stored_label"] == t["final_label"] and not t["copied"]
    if frozen_parent is None:
        frozen_parent = (g[1] != t["stored_parent"] and t["stored_parent"] == t["final_parent"]
                         and not t["copied"])
    return (frozen_label, frozen_parent, frozen_label or g[0] == t["final_label"],
            frozen_parent or g[1] == t["final_parent"])


def _prod_csv(sql: str) -> list[dict]:
    out = subprocess.run([os.path.expanduser("~/bin/prod-sql")], input=sql, capture_output=True, text=True, check=True)
    csv.field_size_limit(sys.maxsize)
    return list(csv.DictReader(io.StringIO(out.stdout)))


def fetch(data: Path) -> None:
    import review_feedback_report as rfr

    data.mkdir(parents=True, exist_ok=True)
    (data / "workbooks").mkdir(exist_ok=True)
    sheets = _prod_csv(SHEETS_SQL)
    rows = _prod_csv(rfr.EXTRACT_SQL)

    by_sheet: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        by_sheet.setdefault((r["boq"], r["sheet_name"]), []).append(r)

    boqs: dict[str, dict] = {}
    for s in sheets:
        key = (s["boq"], s["sheet_name"])
        if key in DROPPED_SHEETS or key not in by_sheet:
            continue
        b = boqs.setdefault(s["boq"], {
            "project": s["project"], "boq_name": s["boq_name"], "version": int(s["version"] or 1),
            "tax_treatment": s["tax_treatment"] or "Pre-tax", "source_file_url": s["source_file_url"],
            "split": split_of(s["boq"], s["project"]), "sheets": {},
        })
        sheet_rows = by_sheet[key]
        excel_of = {int(r["row_index"]): int(r["excel_row"]) for r in sheet_rows}
        truth = []
        for r in sheet_rows:
            final_label, final_parent = rfr.final_answer(r)
            stored_parent = rfr._parent(r["parent_index"])
            truth.append({
                "excel_row": int(r["excel_row"]),
                "final_label": final_label,
                "final_parent": None if final_parent == rfr.ROOT else excel_of.get(final_parent),
                "stored_label": r["parser_classification"] or r["classification"],
                "stored_parent": None if stored_parent == rfr.ROOT else excel_of.get(stored_parent),
                "copied": r["revision_carry_status"] == "Copied",
                "skip": bool(rfr._true(r["is_excluded"]) or rfr._true(r["is_synthetic"])
                             or (rfr._int(r["merged_into_row"]) or 0) > 0),
                "committed_at": (r["committed_at"] or "")[:10],
            })
        b["sheets"][s["sheet_name"]] = {"config": json.loads(s["sheet_config"]), "rows": truth}

    for name, b in boqs.items():
        q = urllib.parse.parse_qs(urllib.parse.urlparse(b["source_file_url"]).query)
        key = urllib.parse.unquote(q["key"][0])
        ext = os.path.splitext(urllib.parse.unquote(q.get("file_name", ["x.xlsx"])[0]))[1].lower()
        dest = data / "workbooks" / f"{name}{ext if ext in ('.xlsx', '.xlsm') else '.xlsx'}"
        b["workbook"] = str(dest.relative_to(data))
        if not dest.exists():
            subprocess.run(["gcloud", "storage", "cp", "--quiet", f"{BUCKET}/{key}", str(dest)], check=True,
                           capture_output=True)

    (data / "dataset.json").write_text(json.dumps(boqs, indent=1))
    n_rows = sum(len(s["rows"]) for b in boqs.values() for s in b["sheets"].values())
    n_sheets = sum(len(b["sheets"]) for b in boqs.values())
    print(f"fetched {len(boqs)} BoQs, {n_sheets} sheets, {n_rows:,} rows -> {data}")


def _reader_fingerprint() -> str:
    parts = [(HERE.parent / f).read_bytes() for f in ("reader.py", "workbook_repair.py")]
    return hashlib.sha1(b"".join(parts)).hexdigest()[:12]


class _CachingReader:
    """Serves BoqReader.iter_rows from a per-workbook pickle, so a replay re-runs only the classify and
    hierarchy code. Opening a workbook twice with openpyxl is most of a replay's time. The cache key
    includes a hash of reader.py and workbook_repair.py, so a change to either reads the files again."""

    def __init__(self, path: str, cache_file: Path) -> None:
        self._path, self._cache_file, self._real, self.dirty = path, cache_file, None, False
        self._cache = pickle.loads(cache_file.read_bytes()) if cache_file.exists() else {}

    def _reader(self):
        if self._real is None:
            from nirmaan_stack.services.boq_parser.reader import BoqReader
            self._real = BoqReader(self._path)
        return self._real

    def iter_rows(self, sheet_name, start_row=1, end_row=None, text_role_columns=None, merge_roles=None,
                  data_start=1):
        key = (sheet_name, start_row, end_row, tuple(sorted(text_role_columns or ())),
               tuple(sorted((merge_roles or {}).items())), data_start)
        if key not in self._cache:
            self._cache[key] = list(self._reader().iter_rows(
                sheet_name, start_row=start_row, end_row=end_row, text_role_columns=text_role_columns,
                merge_roles=merge_roles, data_start=data_start))
            self.dirty = True
        return iter(pickle.loads(pickle.dumps(self._cache[key])))

    def __getattr__(self, attr):
        return getattr(self._reader(), attr)

    def save(self) -> None:
        if self.dirty:
            self._cache_file.write_bytes(pickle.dumps(self._cache))


def _features(cr) -> dict:
    return {
        "sl_no": cr.sl_no_value or "", "description": (cr.description or "")[:90].replace("\n", " "),
        "unit": cr.unit or "", "qty": cr.qty, "rate": any(v for v in (cr.rate_supply, cr.rate_install, cr.rate_combined)),
        "amount": bool(cr.amount_total), "warnings": ";".join(cr.warnings)[:120],
    }


def parse_dataset_boq(name: str, b: dict, data: str):
    """Re-run this checkout's parser on one dataset BoQ with its saved sheet configs: (ParsedBoq, None), or
    (None, error text). The workbook is read through a per-workbook reader cache (see _CachingReader)."""
    from nirmaan_stack.services.boq_parser import orchestrator
    from nirmaan_stack.services.boq_parser.config import MappingConfig, MasterBoqMetadata, SheetConfig
    from nirmaan_stack.services.boq_parser.workbook_repair import repair_in_place

    src = Path(data) / b["workbook"]
    cache_dir = Path(data) / "reader_cache"
    cache_dir.mkdir(exist_ok=True)
    cache_file = cache_dir / f"{name}.{_reader_fingerprint()}.pkl"
    readers: list[_CachingReader] = []

    def make_reader(path):
        readers.append(_CachingReader(path, cache_file))
        return readers[-1]

    orchestrator.BoqReader = make_reader
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, src.name)
        shutil.copy2(src, path)
        try:
            repair_in_place(path)
        except Exception:
            pass
        sheet_configs = [SheetConfig.model_validate({**s["config"], "sheet_name": sn}) for sn, s in b["sheets"].items()]
        try:
            parsed = orchestrator.parse_boq(path, MappingConfig(
                project=b["project"] or "",
                master_boq=MasterBoqMetadata(boq_name=b["boq_name"] or "", version=b["version"],
                                             tax_treatment=b["tax_treatment"]),
                sheets=sheet_configs,
            ))
        except Exception as exc:
            return None, f"{type(exc).__name__}: {exc}"[:300]
        for r in readers:
            r.save()
    return parsed, None


def _replay_boq(args: tuple[str, dict, str]) -> dict:
    name, b, data = args
    t0 = time.monotonic()
    out: dict = {"boq": name, "error": None, "sheets": {}}
    parsed, out["error"] = parse_dataset_boq(name, b, data)
    if parsed is None:
        return out
    for sheet in parsed.sheets:
        rr = sheet.resolved_rows
        excel = [r.classified_row.raw_row.row_number for r in rr]
        out["sheets"][sheet.sheet_name] = {
            excel[i]: (r.classified_row.classification.value,
                       None if r.parent_index is None or r.parent_index < 0 else excel[r.parent_index],
                       _features(r.classified_row))
            for i, r in enumerate(rr)
        }
    out["seconds"] = round(time.monotonic() - t0, 1)
    return out


def score(data: Path, out_path: Path | None, workers: int, rows_out: Path | None, freeze: bool,
          all_rows: bool = False, replay=None) -> dict:
    """Truth is only trusted where the reviewer saw what today's parser gives, or chose an answer themselves.
    A row the parser now answers differently, whose old answer the reviewer left alone, is unscored. The
    unscored rows and the sheets whose replay reads other rows are frozen at the baseline (--freeze), so a
    later change that breaks a good row still counts against it."""
    boqs = json.loads((data / "dataset.json").read_text())
    frozen_path = data / "frozen.json"
    frozen = None
    if frozen_path.exists() and not freeze:
        raw = json.loads(frozen_path.read_text())
        frozen = {k: set(v) for k, v in raw.items()}
    elif not freeze:
        sys.exit(f"no {frozen_path}: run the baseline with --freeze first")
    new_frozen = {"skip_sheets": [], "unseen_label": [], "unseen_parent": []}
    results = []
    started = time.monotonic()
    jobs = [(n, b, str(data)) for n, b in sorted(boqs.items())]
    if workers <= 1:
        results = [(replay or _replay_boq)(j) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for res in pool.map(replay or _replay_boq, jobs, chunksize=1):
                results.append(res)
                if len(results) % 25 == 0:
                    print(f"  {len(results)}/{len(boqs)} BoQs, {time.monotonic() - started:.0f}s", flush=True)

    tally = {sp: Counter() for sp in ("train", "test")}
    confusion = {sp: Counter() for sp in ("train", "test")}
    proof = Counter()
    drift, drift_boqs = Counter(), Counter()
    row_set_differs, row_set_rows = Counter(), Counter()
    errors = []
    diff_rows = []
    for res in results:
        b = boqs[res["boq"]]
        sp = split_of(res["boq"], b["project"])
        if res["error"]:
            errors.append((res["boq"], res["error"]))
        for sheet_name, s in b["sheets"].items():
            got = res["sheets"].get(sheet_name, {})
            sheet_key = f"{res['boq']}|{sheet_name}"
            differs = (sheet_key in frozen["skip_sheets"] if frozen
                       else set(got) != {t["excel_row"] for t in s["rows"]})
            if differs:
                new_frozen["skip_sheets"].append(sheet_key)
                row_set_differs[sp] += 1
                row_set_rows[sp] += len(s["rows"])
                continue
            for t in s["rows"]:
                if t["skip"]:
                    continue
                g = got.get(t["excel_row"]) or got.get(str(t["excel_row"]))
                if not t["copied"]:
                    proof["rows"] += 1
                    if g and g[0] == t["stored_label"]:
                        proof["label same"] += 1
                    if g and g[1] == t["stored_parent"]:
                        proof["parent same"] += 1
                    elif g:
                        drift_boqs[(res["boq"], t["committed_at"])] += 1
                        drift[("replay right" if g[1] == t["final_parent"] else "replay wrong")
                              + (", stored right" if t["stored_parent"] == t["final_parent"] else ", stored wrong")] += 1
                if t["final_label"] in NO_STRUCTURE:
                    continue
                c = tally[sp]
                c["rows"] += 1
                if g is None:
                    c["row missing"] += 1
                    c["label wrong"] += 1
                    c["parent wrong"] += 1
                    continue
                row_key = f"{sheet_key}|{t['excel_row']}"
                label_unseen, parent_unseen, label_ok, parent_ok = row_verdict(
                    t, g, *((row_key in frozen["unseen_label"], row_key in frozen["unseen_parent"]) if frozen
                            else (None, None)))
                if label_unseen:
                    new_frozen["unseen_label"].append(row_key)
                    c["label unscored"] += 1
                if parent_unseen:
                    new_frozen["unseen_parent"].append(row_key)
                    c["parent unscored"] += 1
                c["label wrong"] += not label_ok
                c["parent wrong"] += not parent_ok
                if not label_ok:
                    confusion[sp][f"{g[0]} -> {t['final_label']}"] += 1
                if rows_out and (all_rows or not label_ok or not parent_ok):
                    diff_rows.append({"split": sp, "boq": res["boq"], "sheet": sheet_name,
                                      "excel_row": t["excel_row"], "parser_label": g[0],
                                      "final_label": t["final_label"], "parser_parent": g[1],
                                      "final_parent": t["final_parent"],
                                      "parser_parent_label": (got.get(g[1]) or ("",))[0] if g[1] else "",
                                      "label_ok": label_ok, "parent_ok": parent_ok, **g[2]})
    summary = {
        "boqs": len(boqs), "parse_errors": len(errors), "errors": errors[:20],
        "sheets_skipped_row_set_differs": dict(row_set_differs), "rows_in_them": dict(row_set_rows),
        "proof": dict(proof), "parent_drift": dict(drift),
        "parent_drift_boqs": [[*k, v] for k, v in drift_boqs.most_common(15)],
        **{sp: {**dict(tally[sp]), "mistakes": tally[sp]["label wrong"] + tally[sp]["parent wrong"],
                "confusion": confusion[sp].most_common(12)} for sp in tally},
    }
    for sp in ("train", "test"):
        t = summary[sp]
        n = t.get("rows", 0) or 1
        print(f"{sp:5}: rows {t.get('rows', 0):>7,}  label wrong {t.get('label wrong', 0):>6,} "
              f"({100 * t.get('label wrong', 0) / n:.2f}%)  parent wrong {t.get('parent wrong', 0):>6,} "
              f"({100 * t.get('parent wrong', 0) / n:.2f}%)  MISTAKES {t['mistakes']:,}")
    p = proof["rows"] or 1
    print(f"proof: replay = stored parse on {proof['label same']:,}/{proof['rows']:,} labels "
          f"({100 * proof['label same'] / p:.2f}%), {proof['parent same']:,} parents ({100 * proof['parent same'] / p:.2f}%)")
    print(f"sheets skipped, replay reads other rows than the stored parse: {dict(row_set_differs)} "
          f"({dict(row_set_rows)} rows)")
    print(f"parent drift (replay != stored): {dict(drift)}; top BoQs {drift_boqs.most_common(6)}")
    slow = sorted(results, key=lambda r: -r.get("seconds", 0))[:3]
    print(f"work: {len(boqs)} BoQs replayed in {time.monotonic() - started:.0f}s, {len(errors)} parse errors; "
          f"slowest {[(r['boq'], r.get('seconds')) for r in slow]}")
    if freeze:
        frozen_path.write_text(json.dumps(new_frozen))
        print(f"froze {len(new_frozen['skip_sheets'])} sheets, {len(new_frozen['unseen_label'])} label and "
              f"{len(new_frozen['unseen_parent'])} parent rows as unscored -> {frozen_path}")
    if out_path:
        out_path.write_text(json.dumps(summary, indent=1))
    if rows_out:
        with open(rows_out, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(diff_rows[0]) if diff_rows else ["split"])
            w.writeheader()
            w.writerows(diff_rows)
    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["fetch", "score"])
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--rows-out", type=Path, help="score: write every row the replay gets wrong")
    ap.add_argument("--all-rows", action="store_true", help="score: --rows-out writes every scored row")
    ap.add_argument("--freeze", action="store_true", help="score: record the unscored rows (baseline only)")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    if a.cmd == "fetch":
        sys.path.insert(0, str(HERE.parent))
        fetch(a.data)
    else:
        score(a.data, a.out, a.workers, a.rows_out, a.freeze, a.all_rows)


if __name__ == "__main__":
    main()
