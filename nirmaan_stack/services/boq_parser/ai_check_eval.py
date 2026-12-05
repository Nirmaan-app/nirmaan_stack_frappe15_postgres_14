"""Replay the parser plus the Claude check offline on past production sheets, and score what the reviewer would face.

Built on replay_eval's data folder (dataset.json, workbooks, frozen.json). Per run:

    python ai_check_eval.py prepare --data DIR --run NAME --split test --sample 100 [--seed 1]
        replays this checkout's parser, builds the review rows, the guidance (examples from TRAIN projects only,
        never the checked project) and every chunk prompt exactly as production renders it -> DIR/ai/NAME/
    python ai_check_eval.py submit  --data DIR --run NAME      # one Message Batch (half price); needs a key
    python ai_check_eval.py collect --data DIR --run NAME      # waits for the batch, parses every answer
    python ai_check_eval.py score   --data DIR --run NAME [--run NAME2 ...]

Score, per scored row (replay_eval's truth and frozen rules): the answer shown is the parser's after the sure
changes; a row is FLAGGED by the review screen's rules (review_flags.row_flags with no user edit yet). Then
    missed      = shown answer wrong, no flag on it        (the reviewer has to find it alone)
    wrong flag  = shown answer right, flagged anyway        (the reviewer checks it for nothing)
    caught      = shown answer wrong and flagged; "fix right" when Claude's own answer is the reviewer's.
Headline: missed + wrong flags, labels and parents added, lower is better. "no Claude" is the same rows with
every Claude answer removed (only the unit / quantity rule flags), so it shows what the check adds.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import random
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))

from nirmaan_stack.services.boq_parser.replay_eval import (  # noqa: E402
    NO_STRUCTURE, parse_dataset_boq, row_verdict, split_of,
)

# Production settings (BOQ Upload Review AI Settings, read 2026-12-03). No thinking or effort is sent, so
# claude-opus-5-5 runs adaptive thinking at its default effort, as production does.
MODEL = "claude-opus-5-5"
MAX_TOKENS = 100000
PRICE_IN, PRICE_OUT = 4.0, 20.0           # $ per million tokens, claude-opus-5-5
BATCH_FACTOR = 0.5
CHARS_PER_TOKEN = 3.0                      # the prepare estimate only; collect reports the real usage


def _ai_modules():
    """boq_ai_assist and boq_ai_guidance (imported late: they need frappe, which on a machine without a bench is a
    stand-in on PYTHONPATH giving logger, log_error, get_traceback and conf; see boq-parse-eval-data/ai-eval.sh)."""
    from nirmaan_stack.services import boq_ai_assist, boq_ai_guidance
    return boq_ai_assist, boq_ai_guidance


def _derived_levels(rows: list[dict]) -> None:
    """commit_validation.derive_effective_levels with no user edit: a preamble is 1 + its preamble ancestors."""
    by_idx = {r["row_index"]: r for r in rows}
    for r in rows:
        if r["classification"] != "preamble":
            r["effective_level"] = None
            continue
        level, seen, cur = 1, {r["row_index"]}, r["parent_index"]
        while cur not in (None, -1) and cur not in seen and len(seen) < 61 and cur in by_idx:
            seen.add(cur)
            level += by_idx[cur]["classification"] == "preamble"
            cur = by_idx[cur]["parent_index"]
        r["effective_level"] = level


def _review_rows(args: tuple[str, dict, str]) -> dict:
    """{sheet_name: [review row dict]} as parse_run.flatten_resolved_row stores them (the fields the check reads)."""
    name, b, data = args
    parsed, error = parse_dataset_boq(name, b, data)
    if parsed is None:
        return {"boq": name, "error": error, "sheets": {}}
    sheets = {}
    for sheet in parsed.sheets:
        rows = []
        for i, rr in enumerate(sheet.resolved_rows):
            cr = rr.classified_row
            rows.append({
                "row_index": i, "source_row_number": cr.raw_row.row_number, "classification": cr.classification.value,
                "parent_index": rr.parent_index if rr.parent_index is not None else -1, "level": rr.level,
                "sl_no_value": cr.sl_no_value, "description": cr.description, "unit": cr.unit,
                "qty_total": rr.qty_total, "qty_by_area": rr.qty_by_area,
                "merged_into_row": cr.raw_row.merged_into_row or 0,
            })
        _derived_levels(rows)
        sheets[sheet.sheet_name] = rows
    return {"boq": name, "error": None, "sheets": sheets}


def _library(boqs: dict, replayed: dict, A, G):
    """Examples from every truth row of the TRAIN projects (text from the replayed parse, type from the reviewer)."""
    rows = []
    for name, b in boqs.items():
        if split_of(name, b["project"]) != "train":
            continue
        for sn, s in b["sheets"].items():
            by_excel = {r["source_row_number"]: r for r in replayed.get(name, {}).get(sn, [])}
            for t in s["rows"]:
                r = by_excel.get(t["excel_row"])
                if r is None or t["skip"]:
                    continue
                rows.append({"boq": name, "sheet": sn, "excel_row": t["excel_row"],
                             "sl_no": (r["sl_no_value"] or "").strip(), "description": (r["description"] or "").strip(),
                             "unit": (r["unit"] or "").strip(), "has_qty": A._row_has_qty(r),
                             "truth_type": t["final_label"]})
    return G.ExamplesLibrary(rows)


def _eligible(boqs: dict, frozen: dict, split: str) -> list[tuple[str, str]]:
    out = []
    for name, b in sorted(boqs.items()):
        if split_of(name, b["project"]) != split:
            continue
        for sn, s in sorted(b["sheets"].items()):
            if f"{name}|{sn}" in frozen["skip_sheets"]:
                continue
            if any(not t["skip"] and t["final_label"] not in NO_STRUCTURE for t in s["rows"]):
                out.append((name, sn))
    return out


_SHARED: dict = {}   # set before the render pool forks, so every worker reads the one library


def _params(prompt: str) -> dict:
    """One request's body: production's model and max_tokens; an effort only when an experiment sets one."""
    params = {"model": MODEL, "max_tokens": MAX_TOKENS, "messages": [{"role": "user", "content": prompt}]}
    if _SHARED.get("effort"):
        params["output_config"] = {"effort": _SHARED["effort"]}
    return params


def _render_sheet(job: tuple[int, str, str, frozenset]) -> dict | None:
    """One sheet's guidance (the slow part: about a minute on a big sheet) and every chunk prompt."""
    A, G = _ai_modules()
    k, name, sn, exclude = job
    rows = _SHARED["replayed"].get(name, {}).get(sn)
    if not rows:
        return None
    guidance = G.guidance_for_rows(rows, _SHARED["library"], exclude)
    idx_map, plan = A.plan_chunks(rows)
    chunks, requests = [], []
    for c, (chunk, context, allowed) in enumerate(plan):
        cid = f"s{k:04d}c{c:02d}"
        prompt = A._render_chunk_prompt(sn, chunk, context, guidance)
        requests.append({"custom_id": cid, "params": _params(prompt)})
        chunks.append({"id": cid, "allowed": None if allowed is None else sorted(allowed)})
    return {"sheet": {"boq": name, "sheet": sn, "rows": rows, "chunks": chunks,
                      "idx_map": {str(e): i for e, i in idx_map.items()}}, "requests": requests}


def prepare(data: Path, run: str, split: str, sample: int, seed: int, workers: int,
            sheets_file: Path | None = None, effort: str | None = None) -> None:
    """Pick the run's sheets (a seeded sample of the split, or a fixed list), replay the parser, build the examples
    library and every chunk prompt, and write DIR/ai/<run>/: requests.jsonl, sheets.json and meta.json."""
    A, G = _ai_modules()
    boqs = json.loads((data / "dataset.json").read_text())
    frozen = {k: set(v) for k, v in json.loads((data / "frozen.json").read_text()).items()}
    eligible = _eligible(boqs, frozen, split)
    if sheets_file:     # a fixed list of [boq, sheet] (e.g. the sheets production's check ran on)
        listed = {tuple(x) for x in json.loads(sheets_file.read_text())}
        chosen = sorted(x for x in eligible if x in listed)
        if len(chosen) != len(listed):
            sys.exit(f"{len(listed) - len(chosen)} listed sheets are not eligible {split} sheets")
    else:
        chosen = sorted(random.Random(seed).sample(eligible, min(sample, len(eligible))))
    need = sorted({n for n, b in boqs.items() if split_of(n, b["project"]) == "train"} | {n for n, _ in chosen})
    replayed = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for res in pool.map(_review_rows, [(n, boqs[n], str(data)) for n in need], chunksize=1):
            if res["error"]:
                print(f"parse error {res['boq']}: {res['error']}", file=sys.stderr)
            replayed[res["boq"]] = res["sheets"]
    library = _library(boqs, replayed, A, G)
    _SHARED.update(replayed=replayed, library=library, effort=effort)
    by_project: dict[str, set] = {}
    for n, b in boqs.items():
        by_project.setdefault(b["project"] or n, set()).add(n)

    out = data / "ai" / run
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(k, name, sn, frozenset(by_project[boqs[name]["project"] or name])) for k, (name, sn) in enumerate(chosen)]
    sheets, chars = [], 0
    with open(out / "requests.jsonl", "w") as req, ProcessPoolExecutor(
            max_workers=workers, mp_context=multiprocessing.get_context("fork")) as pool:
        for res in pool.map(_render_sheet, jobs, chunksize=1):
            if res is None:
                continue
            sheets.append(res["sheet"])
            for r in res["requests"]:
                chars += len(r["params"]["messages"][0]["content"])
                req.write(json.dumps(r) + "\n")
    meta = {"split": split, "sample": sample, "seed": seed, "sheets_file": str(sheets_file or ""), "effort": effort or "", "model": MODEL, "prompt_version": A.PROMPT_VERSION,
            "library_rows": library.N, "sheets": len(sheets), "requests": sum(len(s["chunks"]) for s in sheets),
            "rows": sum(len(s["rows"]) for s in sheets), "prompt_chars": chars}
    (out / "sheets.json").write_text(json.dumps(sheets))
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    tokens = chars / CHARS_PER_TOKEN
    est = tokens / 1e6 * PRICE_IN * BATCH_FACTOR
    print(f"prepared {meta['sheets']} sheets, {meta['requests']} requests, {meta['rows']:,} rows; library "
          f"{library.N:,} train rows; prompts {chars:,} chars = about {tokens:,.0f} input tokens; input cost about "
          f"${est:.2f} in a batch (output not included) -> {out}")


def submit(data: Path, run: str, repeat: int, retry: bool = False) -> None:
    """Send the run's requests as one batch; with retry, only those whose answer in answers{repeat}.json failed
    (a request that errors, e.g. when the account runs out of credit, is not billed)."""
    import anthropic
    out = data / "ai" / run
    requests = [json.loads(line) for line in open(out / "requests.jsonl")]
    if retry:
        failed = {k for k, a in json.loads((out / f"answers{repeat}.json").read_text())["answers"].items()
                  if "suggestions" not in a}
        requests = [r for r in requests if r["custom_id"] in failed]
        if not requests:
            print(f"{run} repeat {repeat}: nothing failed")
            return
    batch = anthropic.Anthropic().messages.batches.create(requests=requests)
    name = f"batch{repeat}-retry.json" if retry else f"batch{repeat}.json"
    (out / name).write_text(json.dumps({"id": batch.id, "requests": len(requests)}))
    print(f"submitted {run} repeat {repeat}: batch {batch.id} with {len(requests)} requests")


def smoke(data: Path, run: str) -> None:
    """Send the run's smallest request directly (full price, a few cents) and parse the answer, before a batch."""
    import anthropic
    A, _ = _ai_modules()
    out = data / "ai" / run
    req = min((json.loads(line) for line in open(out / "requests.jsonl")),
              key=lambda r: len(r["params"]["messages"][0]["content"]))
    s, c = next((s, c) for s in json.loads((out / "sheets.json").read_text()) for c in s["chunks"]
                if c["id"] == req["custom_id"])
    with anthropic.Anthropic().messages.stream(**req["params"]) as stream:
        msg = stream.get_final_message()
    idx_map = {int(e): i for e, i in s["idx_map"].items()}
    sug = A.parse_ai_response(A._safe_text(msg), idx_map, None if c["allowed"] is None else set(c["allowed"]))
    cost = (msg.usage.input_tokens * PRICE_IN + msg.usage.output_tokens * PRICE_OUT) / 1e6
    chars = len(req["params"]["messages"][0]["content"])
    print(f"smoke ok: {req['custom_id']} ({s['boq']} / {s['sheet']}), {len(sug)} suggestions, stop {msg.stop_reason}, "
          f"{msg.usage.input_tokens:,} in / {msg.usage.output_tokens:,} out = ${cost:.3f}; "
          f"{chars / msg.usage.input_tokens:.2f} chars per input token")


def collect(data: Path, run: str, repeat: int, wait: bool, retry: bool = False) -> None:
    """Fetch a batch's answers into answers{repeat}.json; with retry, the retry batch's answers replace the
    failed ones and the usage and cost add up."""
    import time

    import anthropic
    A, _ = _ai_modules()
    out = data / "ai" / run
    client = anthropic.Anthropic()
    batch_id = json.loads((out / (f"batch{repeat}-retry.json" if retry else f"batch{repeat}.json")).read_text())["id"]
    while True:
        b = client.messages.batches.retrieve(batch_id)
        if b.processing_status == "ended" or not wait:
            break
        print(f"  {batch_id}: {b.request_counts}", flush=True)
        time.sleep(60)
    if b.processing_status != "ended":
        sys.exit(f"batch {batch_id} is {b.processing_status}: {b.request_counts}")
    plan = {c["id"]: (s, c) for s in json.loads((out / "sheets.json").read_text()) for c in s["chunks"]}
    answers, usage, errors = {}, Counter(), Counter()
    for res in client.messages.batches.results(batch_id):
        s, c = plan[res.custom_id]
        if res.result.type != "succeeded":
            detail = res.result.type
            err = getattr(res.result, "error", None)
            if err is not None:
                inner = getattr(err, "error", err)
                detail = f"{res.result.type}: {getattr(inner, 'type', '')}: {getattr(inner, 'message', '')}"[:200]
            answers[res.custom_id] = {"error": detail}
            errors[detail] += 1
            usage["errors"] += 1
            continue
        msg = res.result.message
        usage["input"] += msg.usage.input_tokens
        usage["output"] += msg.usage.output_tokens
        try:
            idx_map = {int(e): i for e, i in s["idx_map"].items()}
            allowed = None if c["allowed"] is None else set(c["allowed"])
            answers[res.custom_id] = {"suggestions": A.parse_ai_response(A._safe_text(msg), idx_map, allowed)}
        except Exception as exc:
            answers[res.custom_id] = {"error": f"{type(exc).__name__}: {exc}"[:300]}
            usage["unreadable"] += 1
    cost = (usage["input"] * PRICE_IN + usage["output"] * PRICE_OUT) / 1e6 * BATCH_FACTOR
    path = out / f"answers{repeat}.json"
    if retry:
        old = json.loads(path.read_text())
        answers = {**old["answers"], **answers}
        usage = Counter(old["usage"]) + Counter({k: v for k, v in usage.items() if k != "errors"})
        usage["errors"] = sum(1 for a in answers.values() if "suggestions" not in a)
        cost += old["cost"]
    path.write_text(json.dumps({"usage": dict(usage), "cost": round(cost, 2), "answers": answers}))
    print(f"collected {run} repeat {repeat}{' retry' if retry else ''}: {len(answers)} answers, {dict(usage)}; "
          f"cost ${cost:.2f} (batch price)" + (f"; errors {dict(errors)}" if errors else ""))


def apply_check(rows: list[dict], suggestions: list[dict]) -> dict:
    """{row_index: (shown_label, shown_parent_index, type_flag, parent_flag, claude_label, claude_parent_index)}
    after the sure changes, by the rules of review_flags.apply_sure_changes and review_flags.row_flags for a
    sheet no one has edited yet. Parent indexes are row_index, None for the root."""
    A, _ = _ai_modules()
    sug = {s["row_index"]: s for s in suggestions}
    parent = {r["row_index"]: (None if r["parent_index"] in (None, -1) else r["parent_index"]) for r in rows}
    preamble_parents = {parent[r["row_index"]] for r in rows
                        if r["classification"] == "preamble" and parent[r["row_index"]] is not None}
    out = {}
    for r in rows:
        i, label = r["row_index"], r["classification"]
        s = sug.get(i, {})
        c_label = s.get("ai_suggested_classification")
        if (c_label == "line_item" and s.get("ai_classification_confidence") == "High" and label == "preamble"
                and i not in preamble_parents):
            label = "line_item"
        if s.get("ai_suggested_is_root"):
            c_parent, parent_flag = None, parent[i] is not None
        elif s.get("ai_suggested_parent") is not None and s["ai_suggested_parent"] >= 0:
            c_parent = s["ai_suggested_parent"]
            parent_flag = c_parent != parent[i]
        else:
            c_parent, parent_flag = parent[i], False
        type_flag = bool(c_label and c_label != label) or (
            label != "line_item" and bool((r.get("unit") or "").strip() or A._row_has_qty(r)))
        if (r.get("merged_into_row") or 0) > 0:
            type_flag = parent_flag = False
        out[i] = (label, parent[i], type_flag, parent_flag, c_label or label, c_parent)
    return out


def score_run(data: Path, run: str, no_claude: bool = False, repeat: int = 1) -> Counter:
    """Counts for one repeat of a run (see the module docstring for each count). A sheet with a failed chunk is
    scored without Claude; a revision row copied from the previous version is never flagged, as on the screen."""
    boqs = json.loads((data / "dataset.json").read_text())
    frozen = {k: set(v) for k, v in json.loads((data / "frozen.json").read_text()).items()}
    out = data / "ai" / run
    answers = {} if no_claude else json.loads((out / f"answers{repeat}.json").read_text())["answers"]
    c = Counter()
    for s in json.loads((out / "sheets.json").read_text()):
        sug, failed = [], False
        for ch in s["chunks"]:
            a = answers.get(ch["id"], {})
            failed |= not no_claude and "suggestions" not in a
            sug.extend(a.get("suggestions", []))
        if failed:
            c["sheets with a failed chunk (scored without Claude)"] += 1
            sug = []
        sug = _ai_modules()[0].drop_known_wrong_answers(sug, s["rows"])     # as run_ai_pass returns them
        view = apply_check(s["rows"], sug)
        excel_of = {r["row_index"]: r["source_row_number"] for r in s["rows"]}
        by_excel = {r["source_row_number"]: r["row_index"] for r in s["rows"]}
        sheet_key = f"{s['boq']}|{s['sheet']}"
        truth_rows = boqs[s["boq"]]["sheets"][s["sheet"]]["rows"]
        final_label = {t["excel_row"]: t["final_label"] for t in truth_rows}
        # A preamble Claude rightly retypes: accepting it opens the restructure modal on its children
        # (review_screen.save_review_restructure), so a wrong parent under it is surfaced, not missed.
        retyped_right = {i for i, v in view.items() if v[0] == "preamble" and v[4] != "preamble"
                         and final_label.get(excel_of[i]) == v[4]}
        for t in truth_rows:
            if t["skip"] or t["final_label"] in NO_STRUCTURE or t["excel_row"] not in by_excel:
                continue
            label, par, tflag, pflag, c_label, c_par = view[by_excel[t["excel_row"]]]
            if t["copied"]:     # review_flags.row_flags: a copied revision row has no flag
                tflag = pflag = False
            px = None if par is None else excel_of[par]
            row_key = f"{sheet_key}|{t['excel_row']}"
            lu, pu, lok, pok = row_verdict(t, (label, px), row_key in frozen["unseen_label"],
                                           row_key in frozen["unseen_parent"])
            c["rows"] += 1
            for field, unseen, ok, flag, fix in (
                ("label", lu, lok, tflag, c_label == t["final_label"]),
                ("parent", pu, pok, pflag, (None if c_par is None else excel_of[c_par]) == t["final_parent"]),
            ):
                if unseen:
                    c[f"{field} unscored"] += 1
                elif ok:
                    c[f"{field} wrong flag" if flag else f"{field} right"] += 1
                elif flag:
                    c[f"{field} caught"] += 1
                    c[f"{field} caught, fix right"] += fix
                elif field == "parent" and par in retyped_right:
                    c["parent surfaced by a right retype"] += 1
                else:
                    c[f"{field} missed"] += 1
        c["sure changes"] += sum(1 for r in s["rows"] if view[r["row_index"]][0] != r["classification"])
    c["headline"] = sum(c[f"{f} {k}"] for f in ("label", "parent") for k in ("missed", "wrong flag"))
    return c


def _line(name: str, c: Counter) -> str:
    def part(f):
        wrong = c[f"{f} missed"] + c[f"{f} caught"]
        caught = f"{100 * c[f'{f} caught'] / wrong:.1f}%" if wrong else "-"
        surfaced = f", surfaced {c['parent surfaced by a right retype']:,}" if f == "parent" else ""
        return (f"{f}: missed {c[f'{f} missed']:,}, wrong flags {c[f'{f} wrong flag']:,}, caught "
                f"{c[f'{f} caught']:,}/{wrong:,} = {caught} (fix right {c[f'{f} caught, fix right']:,}){surfaced}")
    return f"{name:16} HEADLINE {c['headline']:,} | {part('label')} | {part('parent')} | rows {c['rows']:,}"


def score(data: Path, runs: list[str]) -> None:
    """Every run with every repeat collected so far, then the median headline of each run's repeats."""
    import statistics
    print(_line("no Claude", score_run(data, runs[0], no_claude=True)))
    results = {}
    for run in runs:
        repeats = sorted(int(f.stem[7:]) for f in (data / "ai" / run).glob("answers*.json"))
        heads = []
        for r in repeats:
            results[f"{run}#{r}"] = c = score_run(data, run, repeat=r)
            heads.append(c["headline"])
            print(_line(f"{run}#{r}", c))
            extra = {k: v for k, v in c.items() if k.startswith("sheets with") or k == "sure changes"}
            if extra:
                print(f"{'':16} {extra}")
        if heads:
            print(f"{run:16} median headline {statistics.median(heads):,} over {len(heads)} repeats {heads}")
    (data / "ai" / runs[0] / "score.json").write_text(json.dumps({r: dict(c) for r, c in results.items()}, indent=1))


def main() -> None:
    """Command line: prepare, smoke, submit, collect or score (see the module docstring)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["prepare", "smoke", "submit", "collect", "score"])
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--run", required=True, action="append")
    ap.add_argument("--split", choices=["train", "test"], default="test")
    ap.add_argument("--sample", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--no-wait", action="store_true")
    ap.add_argument("--sheets", type=Path, help="prepare: JSON list of [boq, sheet] to use instead of a sample")
    ap.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"],
                    help="prepare: send this output_config effort (production sends none: the model default)")
    ap.add_argument("--repeat", type=int, default=1, help="submit / collect: which repeat of the run")
    ap.add_argument("--retry", action="store_true", help="submit / collect: only the requests that failed")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()
    if a.cmd == "prepare":
        prepare(a.data, a.run[0], a.split, a.sample, a.seed, a.workers, a.sheets, a.effort)
    elif a.cmd == "smoke":
        smoke(a.data, a.run[0])
    elif a.cmd == "submit":
        submit(a.data, a.run[0], a.repeat, a.retry)
    elif a.cmd == "collect":
        collect(a.data, a.run[0], a.repeat, not a.no_wait, a.retry)
    else:
        score(a.data, a.run)


if __name__ == "__main__":
    main()
