"""Compare one priced download with the BoQ's original workbook and the DB (spec #1773, stories 21-26).

    devenv.sh script <task> .claude/skills/verify/bin/boq_merged_rows_download_check.py \
        <db.json> <download.xlsx> <response.json> <note.txt> <client|bcs>

Run by `walk_boq_merged_rows_job.py` in the env, where openpyxl is installed (the host's Python has none). Its inputs
sit in the task env's `tmp/`: the `DOWNLOAD` JSON of `boq_merged_rows_download_db.py` (its `original` the workbook
it fetched), the file the browser saved, the endpoint's response and the result note's text. Prints one `seen` or
`FAILED` line per check; reads no DB and writes nothing.
"""

import json
import sys

import openpyxl
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import get_column_letter

FIGURE_ROLES = ("qty", "rate", "amount")  # matched as a part of the stored role name
MERGE_ROLES = ("unit", "qty", "rate", "amount")  # the spec's "a merge over Unit, Qty, Rate or Amount"


def check(ok: bool, what: str) -> None:
    print(("seen   " if ok else "FAILED ") + what)


def figure_col(role) -> bool:
    return bool(role) and any(k in role for k in FIGURE_ROLES)


def workbook_marks(ws, roles: dict, header_row: int) -> dict:
    """{merged row: top row}, read from the client's workbook by the spec's words, not the parser's code: a row below the
    top of a vertical merge (starting under the header) over a Unit, Qty, Rate or Amount column; under a merge over no
    Rate or Amount column, only a row with no Qty or Rate of its own (a value in a cell no merge covers; #1773 Q1)."""
    cols = {c: r for c, r in roles.items() if r and any(k in r for k in MERGE_ROLES)}
    own_cols = [c for c, r in cols.items() if "qty" in r or "rate" in r]
    out: dict = {}
    for rng in ws.merged_cells.ranges:
        if rng.max_row == rng.min_row or rng.min_row <= header_row:
            continue
        letters = {get_column_letter(i) for i in range(rng.min_col, rng.max_col + 1)}
        hit = letters & set(cols)
        if not hit:
            continue
        priced = any("rate" in cols[c] or "amount" in cols[c] for c in hit)
        for r in range(rng.min_row + 1, rng.max_row + 1):
            own = any(not isinstance(ws[f"{c}{r}"], MergedCell) and ws[f"{c}{r}"].value not in (None, "")
                      for c in own_cols)
            if priced or not own:
                out.setdefault(r, rng.min_row)
    return out


def left_out_line(sheet: str, values: int, costs: int = 0) -> str | None:
    """The hub's result line, written from the spec's wording (mergedRowLeftOutLines)."""
    parts = [f"{values} value{'s' if values != 1 else ''}" if values else None,
             f"{costs} BCS cost{'s' if costs != 1 else ''}" if costs else None]
    parts = [p for p in parts if p]
    if not parts:
        return None
    were = "was" if values + costs == 1 else "were"
    return f"{sheet.strip() or sheet}: {' and '.join(parts)} on merged rows {were} left out."


def style_key(cell) -> tuple:
    b = cell.border
    return (cell.number_format, *(getattr(getattr(b, s), "style", None) for s in ("left", "right", "top", "bottom")))


def compare(db: dict, kind: str, path: str, response: dict, note_text: str) -> None:
    boq = db["boq"]
    orig_wb = openpyxl.load_workbook(db["original"], data_only=False)
    got_wb = openpyxl.load_workbook(path, data_only=False)
    tag = f"{kind} {boq}"
    check(set(got_wb.sheetnames) == set(orig_wb.sheetnames), f"S21 {tag}: the file opens with the original's sheets")
    for s in db["sheets"]:
        sn, merged = s["sheet"], {int(k): v for k, v in s["merged"].items()}
        if sn not in response.get("exported_sheets", []):
            check(False, f"S21 {tag} {sn!r}: the sheet is exported")
            continue
        ow, gw = orig_wb[sn], got_wb[sn]
        o_merges = {str(r) for r in ow.merged_cells.ranges}
        g_merges = {str(r) for r in gw.merged_cells.ranges}
        check(g_merges == o_merges, f"S25 {tag} {sn!r}: its {len(o_merges)} merges are exactly the original's "
                                    f"(lost {sorted(o_merges - g_merges)[:5]}, added {sorted(g_merges - o_merges)[:5]})")
        figure_cols = [c for c, r in s["roles"].items() if figure_col(r)]
        if kind == "client":
            want = workbook_marks(ow, s["roles"], int(s["header_row"]))
            check(want == merged, f"S27/S32 {tag} {sn!r}: the job's {len(merged)} marks are the merged rows the client's "
                                  f"workbook holds ({len(want)}; job only {sorted(set(merged) - set(want))[:5]}, "
                                  f"workbook only {sorted(set(want) - set(merged))[:5]}, other top "
                                  f"{[r for r in want if r in merged and want[r] != merged[r]][:5]})")
        # S22: rates on top rows; nothing written on a merged row.
        rates = s["rates"]
        on_merged = [p for p in rates if int(p[0]) in merged]
        covered = [p for p in rates if int(p[0]) not in merged and isinstance(ow[f"{p[1]}{int(p[0])}"], MergedCell)]
        writable = [p for p in rates if p not in on_merged and p not in covered
                    and ow[f"{p[1]}{int(p[0])}"].data_type != "f"]
        wrong = [(p[0], p[1], p[2], gw[f"{p[1]}{int(p[0])}"].value) for p in writable
                 if float(gw[f"{p[1]}{int(p[0])}"].value or 0) != float(p[2] or 0)]
        check(not wrong, f"S22 {tag} {sn!r}: all {len(writable)} stored rates on top/unmerged rows are in the file "
                         f"(wrong: {wrong[:5]})")
        dirty = [(r, c, ow[f"{c}{r}"].value, gw[f"{c}{r}"].value) for r in merged for c in figure_cols
                 if gw[f"{c}{r}"].value != ow[f"{c}{r}"].value]
        check(not dirty, f"S22 {tag} {sn!r}: the {len(merged)} merged rows' figure cells keep the original's values "
                         f"(changed: {dirty[:5]})")
        remark_col = (response.get("remark_columns") or {}).get(sn)
        written_remarks = [r for r in s["remarks"] if int(r[0]) not in merged]
        check(bool(remark_col) == bool(written_remarks),
              f"S22 {tag} {sn!r}: a remark column {remark_col!r} exactly when a row not merged holds a remark "
              f"({len(written_remarks)})")
        if remark_col:
            leaked = [r for r in merged if gw[f"{remark_col}{r}"].value not in (None, "")]
            check(not leaked, f"S22 {tag} {sn!r}: no remark on a merged row in column {remark_col} ({leaked[:5]})")
        # S23: every original cell keeps its border and number format.
        changed = [c.coordinate for row in ow.iter_rows() for c in row
                   if not isinstance(c, MergedCell) and style_key(c) != style_key(gw[c.coordinate])]
        check(not changed, f"S23 {tag} {sn!r}: every cell keeps its border and number format "
                           f"({len(changed)} changed: {changed[:5]})")
        # S24: the BCS cost columns, top rows only.
        costs_on_merged = [c for c in s["costs"] if int(c[0]) in merged]
        if kind == "bcs":
            block = (response.get("cost_blocks") or {}).get(sn)
            if s["bcs_enabled"] and block:
                fields = {"supply": 0, "install": 1, "combined": 2}
                cols = block["cost_columns"]
                kept = [c for c in s["costs"] if int(c[0]) not in merged]
                bad = [(c[0], k) for c in kept for k, col in cols.items()
                       if c[2][fields[k]] is not None and float(gw[f"{col}{int(c[0])}"].value or 0) != float(c[2][fields[k]])]
                block_cols = [*cols.values(), *[x for x in (block.get("total_column"), block.get("margin_column")) if x]]
                on_merged_cells = [(r, col) for r in merged for col in block_cols
                                   if gw[f"{col}{r}"].value not in (None, "")]
                check(not bad, f"S24 {tag} {sn!r}: the {len(kept)} top rows' stored costs are in {cols} (wrong: {bad[:5]})")
                check(not on_merged_cells, f"S24 {tag} {sn!r}: no cost, total or margin on a merged row "
                                           f"in {block_cols} ({on_merged_cells[:5]})")
            else:
                why = (response.get("cost_skipped") or {}).get(sn)
                check(not s["bcs_enabled"] and bool(why),
                      f"S24 {tag} {sn!r}: BCS is off, so no cost block; the download says why ({why!r})")
        # S26: the count left out, and the result note's line.
        merged_values = (len(on_merged) + len(covered) + sum(1 for c in s["colors"] if int(c[0]) in merged)
                         + sum(1 for r in s["remarks"] if int(r[0]) in merged))
        got_values = (response.get("merged_row_values_skipped") or {}).get(sn, 0)
        check(got_values == merged_values,
              f"S26 {tag} {sn!r}: {got_values} values left out = the DB's {len(on_merged)} rates on merged rows + "
              f"{len(covered)} aimed at a covered cell + colours and remarks on merged rows ({merged_values})")
        costs = len(costs_on_merged) if kind == "bcs" else 0
        if kind == "bcs":
            got_costs = (response.get("merged_row_costs_skipped") or {}).get(sn, 0)
            check(got_costs == costs, f"S26 {tag} {sn!r}: {got_costs} BCS costs left out = the DB's {costs} on merged rows")
        line = left_out_line(sn, merged_values, costs)
        if line:
            check(line in note_text, f"S26 {tag} {sn!r}: the result note says {line!r}")
        else:
            check("on merged rows" not in note_text, f"S26 {tag} {sn!r}: nothing left out, and the note says nothing")



db_path, xlsx, resp_path, note_path, kind = sys.argv[1:6]
compare(json.load(open(db_path)), kind, xlsx, json.load(open(resp_path)), open(note_path).read())
