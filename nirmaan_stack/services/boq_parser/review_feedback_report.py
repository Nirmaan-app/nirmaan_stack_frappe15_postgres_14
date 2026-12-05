"""Parser vs Claude vs human: what the BoQ review screen changed, row by row.

For every committed sheet whose review rows still hold the parse that was committed, compare the
row type and parent from three sources: the rule parser, the automatic Claude check (sheets where a
check finished for that parse), and the final answer the reviewer committed. Read-only; stdlib only,
so it runs on the laptop against a CSV pulled from any database.

    python3 review_feedback_report.py --sql | ~/bin/prod-sql > rows.csv          # production
    python3 review_feedback_report.py --sql | docker exec -i frappe_docker_devcontainer-postgresql-1 \
        psql -U postgres -d _37525f6f157ff077 -X -q -A -t > rows.csv            # laptop
    python3 review_feedback_report.py rows.csv [--since 2026-10-15] [--json out.json] [--rows-csv diff.csv]
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict

EXTRACT_SQL = """
COPY (
  SELECT r.boq, r.sheet_name, r.row_index, r.source_row_number AS excel_row, r.sl_no_value,
         left(regexp_replace(coalesce(r.description, ''), '\\s+', ' ', 'g'), 140) AS description,
         r.unit, r.classification, r.parser_classification, r.parent_index,
         r.human_classification, r.human_parent, r.human_is_root, r.edit_log::text AS edit_log,
         r.ai_suggestion_status, r.ai_suggested_classification, r.ai_classification_confidence,
         r.ai_suggested_parent, r.ai_suggested_is_root, r.ai_parent_confidence, r.ai_flags_ok,
         r.promoted_from_line_item, r.needs_classification_review, r.review_reason,
         r.classifier_warnings::text AS classifier_warnings,
         r.is_excluded, r.is_synthetic, r.merged_into_row, r.revision_carry_status,
         b.origin AS boq_origin, s.committed_at,
         EXISTS (SELECT 1 FROM "tabBoQ AI Run Log" l
                 WHERE l.boq = s.boq AND l.sheet_name = s.sheet_name AND l.status = 'Done'
                   AND l.sheet_last_parsed_at = d.last_parsed_at) AS claude_ran
  FROM "tabBoQ Review Row" r
  JOIN "tabBoQ Sheet" s ON s.boq = r.boq AND s.sheet_name = r.sheet_name AND s.is_current = 1
  JOIN "tabBoQ Sheet Draft" d ON d.parent = s.boq AND d.sheet_name = s.sheet_name
  JOIN "tabBOQs" b ON b.name = r.boq
  WHERE d.last_parsed_at <= s.committed_at
    AND EXISTS (SELECT 1 FROM "tabBOQ Nodes" n WHERE n.sheet = s.name AND n.is_current = 1)
  ORDER BY r.boq, r.sheet_name, r.row_index
) TO STDOUT WITH CSV HEADER;
"""

ROOT = "root"
NO_STRUCTURE = {"spacer", "header_repeat"}
KNOCK_ON_REASON = "parent moved:"


def _int(v):
    return int(v) if v not in (None, "") else None


def _true(v):
    return v in ("1", "t", "true", "True")


def _parent(v):
    i = _int(v)
    return ROOT if i is None or i < 0 else i


def final_answer(r):
    """The committed answer; the same precedence as review_screen.resolve_effective."""
    accepted = r["ai_suggestion_status"] == "Accepted"
    label = r["human_classification"] or (accepted and r["ai_suggested_classification"]) or r["classification"]
    hp, ap = _int(r["human_parent"]), _int(r["ai_suggested_parent"])
    if _true(r["human_is_root"]):
        parent = ROOT
    elif hp is not None and hp >= 0:
        parent = hp
    elif accepted and _true(r["ai_suggested_is_root"]):
        parent = ROOT
    elif accepted and ap is not None and ap >= 0:
        parent = ap
    else:
        parent = _parent(r["parent_index"])
    return label, parent


def claude_answer(r):
    """Claude's answer; a row it did not return means it agreed with what it was shown."""
    shown_label, shown_parent = r["classification"], _parent(r["parent_index"])
    if not r["ai_suggestion_status"]:
        return shown_label, shown_parent
    label = r["ai_suggested_classification"] or shown_label
    ap = _int(r["ai_suggested_parent"])
    if _true(r["ai_suggested_is_root"]):
        parent = ROOT
    elif ap is not None and ap >= 0:
        parent = ap
    else:
        parent = shown_parent
    return label, parent


def exclusion(r, keep_all):
    if keep_all:
        return None
    if r["boq_origin"] == "template":
        return "template BoQ (never parsed)"
    if r["revision_carry_status"] == "Copied":
        return "revision row copied from the previous version"
    if _true(r["is_excluded"]) or _true(r["is_synthetic"]):
        return "excluded or synthetic row"
    if (_int(r["merged_into_row"]) or 0) > 0:
        return "merged row"
    return None


def parent_fix_kind(edit_log_text):
    entries = json.loads(edit_log_text) if edit_log_text else []
    reasons = [str(e.get("reason") or "") for e in entries if e.get("field") == "human_parent"]
    if reasons and all(x.startswith(KNOCK_ON_REASON) for x in reasons):
        return "knock-on (a row above was retyped)"
    return "direct"


def build(rows, since, keep_all):
    funnel = Counter()
    out = []
    for r in rows:
        funnel["rows read"] += 1
        if since and (r["committed_at"] or "") < since:
            funnel["committed before --since"] += 1
            continue
        why = exclusion(r, keep_all)
        if why:
            funnel[why] += 1
            continue
        parser_label = r["parser_classification"] or r["classification"]
        parser_parent = _parent(r["parent_index"])
        final_label, final_parent = final_answer(r)
        if not keep_all and parser_label in NO_STRUCTURE and final_label in NO_STRUCTURE:
            funnel["spacer or repeated header, untouched"] += 1
            continue
        claude_ran = _true(r["claude_ran"])
        c_label, c_parent = claude_answer(r) if claude_ran else (None, None)
        out.append({
            "boq": r["boq"], "sheet": r["sheet_name"], "row_index": _int(r["row_index"]),
            "excel_row": _int(r["excel_row"]), "sl_no": r["sl_no_value"], "description": r["description"],
            "unit": r["unit"], "committed_at": (r["committed_at"] or "")[:10], "claude_ran": claude_ran,
            "parser_label": parser_label, "claude_label": c_label, "final_label": final_label,
            "parser_parent": parser_parent, "claude_parent": c_parent, "final_parent": final_parent,
            "claude_label_conf": r["ai_classification_confidence"] if r["ai_suggested_classification"] else "",
            "claude_parent_conf": r["ai_parent_confidence"] if c_parent != parser_parent else "",
            "sure_change": bool(r["parser_classification"]), "looks_ok": _true(r["ai_flags_ok"]),
            "parser_review_reason": r["review_reason"] or "",
            "parser_promoted": _true(r["promoted_from_line_item"]),
            "parent_fix_kind": parent_fix_kind(r["edit_log"]) if parser_parent != final_parent else "",
        })
    funnel["rows compared"] = len(out)
    return out, funnel


def _quadrants(rows, field):
    q = Counter()
    for x in rows:
        p, c, f = x[f"parser_{field}"], x[f"claude_{field}"], x[f"final_{field}"]
        if p == f and c == f:
            q["both right"] += 1
        elif p != f and c == f:
            q["parser wrong, Claude caught it"] += 1
        elif p == f and c != f:
            q["parser right, Claude wrong"] += 1
        elif c == p:
            q["both wrong, Claude agreed with parser (missed)"] += 1
        else:
            q["both wrong, Claude suggested another wrong answer"] += 1
    return q


def summarize(rows):
    n = len(rows)
    claude_rows = [x for x in rows if x["claude_ran"]]
    label_fix = [x for x in rows if x["parser_label"] != x["final_label"]]
    parent_fix = [x for x in rows if x["parser_parent"] != x["final_parent"]]

    def top(counter, k=15):
        return [[list(key) if isinstance(key, tuple) else key, v] for key, v in counter.most_common(k)]

    by_sheet = defaultdict(lambda: Counter())
    for x in rows:
        c = by_sheet[(x["boq"], x["sheet"])]
        c["rows"] += 1
        c["label fixes"] += x["parser_label"] != x["final_label"]
        c["parent fixes"] += x["parser_parent"] != x["final_parent"]
    worst = sorted(by_sheet.items(), key=lambda kv: -(kv[1]["label fixes"] + kv[1]["parent fixes"]))[:15]

    return {
        "rows": n,
        "sheets": len(by_sheet),
        "boqs": len({x["boq"] for x in rows}),
        "parser_label_wrong": len(label_fix),
        "parser_parent_wrong": len(parent_fix),
        "parent_fix_kind": dict(Counter(x["parent_fix_kind"] for x in parent_fix)),
        "label_fix_pairs": top(Counter((x["parser_label"], x["final_label"]) for x in label_fix)),
        "label_fix_parser_reason": top(Counter(
            (x["parser_label"], x["final_label"], x["parser_review_reason"] or "-") for x in label_fix)),
        "claude": {
            "rows": len(claude_rows),
            "sheets": len({(x["boq"], x["sheet"]) for x in claude_rows}),
            "label": dict(_quadrants(claude_rows, "label")),
            "parent": dict(_quadrants(claude_rows, "parent")),
            "sure_changes": sum(x["sure_change"] for x in claude_rows),
            "sure_changes_kept": sum(x["sure_change"] and x["final_label"] == "line_item" for x in claude_rows),
            "looks_ok_ticks": sum(x["looks_ok"] for x in claude_rows),
            "label_wrong_by_confidence": top(Counter(
                (x["claude_label_conf"] or "-", x["claude_label"] == x["final_label"])
                for x in claude_rows if x["claude_label"] != x["parser_label"])),
            "missed_label_pairs": top(Counter(
                (x["parser_label"], x["final_label"]) for x in claude_rows
                if x["parser_label"] != x["final_label"] and x["claude_label"] == x["parser_label"])),
            "wrong_suggestion_pairs": top(Counter(
                (x["parser_label"], x["claude_label"]) for x in claude_rows
                if x["claude_label"] != x["parser_label"] and x["claude_label"] != x["final_label"])),
        },
        "worst_sheets": [[boq, sheet, dict(c)] for (boq, sheet), c in worst],
    }


def _pct(a, b):
    return f"{a:,} / {b:,} = {100 * a / b:.1f}%" if b else f"{a:,} / 0"


def print_summary(s, funnel):
    print("Funnel")
    for k, v in funnel.items():
        print(f"  {k:<50} {v:>8,}")
    print(f"\nCompared: {s['rows']:,} rows, {s['sheets']:,} sheets, {s['boqs']:,} BoQs")
    print(f"Parser label wrong:  {_pct(s['parser_label_wrong'], s['rows'])}")
    print(f"Parser parent wrong: {_pct(s['parser_parent_wrong'], s['rows'])}  {s['parent_fix_kind']}")
    print("\nParser label -> final label")
    for (p, f), v in s["label_fix_pairs"]:
        print(f"  {p:>16} -> {f:<16} {v:>7,}")
    c = s["claude"]
    print(f"\nClaude-checked: {c['rows']:,} rows, {c['sheets']:,} sheets")
    for field in ("label", "parent"):
        print(f"  {field}")
        for k, v in sorted(c[field].items(), key=lambda kv: -kv[1]):
            print(f"    {k:<52} {_pct(v, c['rows'])}")
    print(f"  sure changes {c['sure_changes']:,}, kept {c['sure_changes_kept']:,}; Looks OK ticks {c['looks_ok_ticks']:,}")
    print("  Claude label suggestions, right? by confidence")
    for (conf, right), v in c["label_wrong_by_confidence"]:
        print(f"    {conf:<8} {'right' if right else 'wrong':<6} {v:>7,}")
    print("  Missed by Claude (parser -> final)")
    for (p, f), v in c["missed_label_pairs"]:
        print(f"    {p:>16} -> {f:<16} {v:>7,}")
    print("  Wrong Claude suggestions (parser -> Claude)")
    for (p, f), v in c["wrong_suggestion_pairs"]:
        print(f"    {p:>16} -> {f:<16} {v:>7,}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", nargs="?")
    ap.add_argument("--sql", action="store_true", help="print the extract SQL and exit")
    ap.add_argument("--since", help="only sheets committed on or after this date (YYYY-MM-DD)")
    ap.add_argument("--keep-all", action="store_true", help="skip every exclusion (for checks)")
    ap.add_argument("--json", help="write the summary as JSON")
    ap.add_argument("--rows-csv", help="write every compared row that any source got wrong")
    a = ap.parse_args()
    if a.sql:
        print(EXTRACT_SQL)
        return
    if not a.csv:
        ap.error("give the CSV from --sql, or --sql")
    csv.field_size_limit(sys.maxsize)
    with open(a.csv, newline="") as fh:
        rows, funnel = build(csv.DictReader(fh), a.since, a.keep_all)
    summary = summarize(rows)
    summary["funnel"] = dict(funnel)
    print_summary(summary, funnel)
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(summary, fh, indent=1, default=str)
    if a.rows_csv:
        diff = [x for x in rows if len({x["parser_label"], x["final_label"], x["claude_label"] or x["parser_label"]}) > 1
                or len({x["parser_parent"], x["final_parent"], x["claude_parent"] if x["claude_ran"] else x["parser_parent"]}) > 1]
        with open(a.rows_csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else [])
            w.writeheader()
            w.writerows(diff)


if __name__ == "__main__":
    main()
