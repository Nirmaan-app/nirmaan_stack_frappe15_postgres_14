#!/usr/bin/env python3
"""Spec #1773 (merged rows) on old BoQs: the marking job, then both priced downloads, as an Estimates Executive.

The job and the downloads fetch client workbooks from the bucket: run this only with the owner's OK. Run the job
first, over every BoQ, with a DB snapshot before it, after it and after the reruns, all into one folder (`--job-dir`):

    snap-0-before.json   devenv.sh script <task> bin/boq_merged_rows_job_db.py <BOQ ...>   (its last line)
    run-1.log            devenv.sh script <task> bin/boq_merged_rows_job_run.py            (every BoQ, timed)
    snap-1-after.json
    run-2.log            boq_merged_rows_job_run.py again: every BoQ is recorded as finished
    run-3-forced.log     boq_merged_rows_job_run.py <the --download BoQs>: forgotten, then read again
    snap-2-rerun.json

    python3 .claude/skills/verify/bin/walk_boq_merged_rows_job.py --task <task> --user <email> --password <pw> \
        --job-dir <dir> --lock "BOQ-26-00430:MATRIX HVAC BOQ" ... --download BOQ-26-00430 --download BOQ-26-00034

DB (from the snapshots): S27 old BoQs are marked by the job; S28 a figure on a marked row is either kept (a value a
person typed, logged as kept) or zeroed as the parser's copy, and no unmarked row's figure moves; S29 not one record
a person entered (rates, BCS costs, categories, remarks, colours, dismissals, choices) changed or went; S31 both
reruns mark, unmark, free and zero nothing, and leave the DB as the first run left it.

Screen (Projects -> the project, under Won or Tendering Projects -> its BoQ tab -> Edit BoQ -> Tendering -> the
sheet's tab, the whole virtualised grid scrolled): S27/S32 the locked rows are exactly the rows the job marked, each
lock's hover text naming its top row; S28 no merged row shows a rate or amount (a kept value stays dormant), and its
Total Quantity shows only its own stored qty (#1773 Q2), else blank.

Downloads (Edit BoQ -> Export -> Download priced tender / Download priced tender with BCS -> Download N sheets), each
file saved beside the screenshots and compared cell by cell with the BoQ's original workbook (fetched once by
`boq_merged_rows_download_db.py`) and the DB: S21 it downloads; S22 every stored rate lands on its row unless that row
is a merged row or the cell is covered by a merge, and a merged row's mapped cells keep the original's values; S23
every cell keeps its border and number format; S24 the BCS cost columns hold each top row's stored cost and nothing
on a merged row; S25 the sheet's merges are exactly the original's; S26 the count left out equals the DB's records on
merged rows (plus rates aimed at a covered cell), and the result note says it in the hub's words.

Exits 1 on any miss.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from drive import benches, save, session, sidebar

DEVENV = Path(__file__).resolve().parents[4] / "scripts" / "devenv" / "devenv.sh"
BIN = Path(__file__).resolve().parent
# The brief's own figure for the owner's BoQ (S32): "BOQ-26-00430 'MATRIX HVAC BOQ': its 15 merged rows marked".
BRIEF_MARKS = {"BOQ-26-00430": 15}

ap = argparse.ArgumentParser()
for flag in ("--task", "--user", "--password", "--job-dir"):
    ap.add_argument(flag, required=True)
ap.add_argument("--lock", action="append", default=[], help="BOQ:Sheet whose pricing grid to scan for locks")
ap.add_argument("--download", action="append", default=[], help="BOQ to download both ways")
a = ap.parse_args()
job = Path(a.job_dir).expanduser()
misses: list[str] = []


def check(ok: bool, what: str) -> None:
    print(("seen   " if ok else "FAILED ") + what)
    if not ok:
        misses.append(what)


def load_json(name: str) -> dict:
    return json.loads((job / name).read_text().strip().splitlines()[-1])


def summary(name: str) -> dict:
    line = next(ln for ln in (job / name).read_text().splitlines() if ln.startswith("SUMMARY "))
    return json.loads(line[len("SUMMARY "):])


# ── The job, from the snapshots: S27, S28, S29, S31 ──
before, after, rerun = load_json("snap-0-before.json"), load_json("snap-1-after.json"), load_json("snap-2-rerun.json")
run1, run2, run3 = summary("run-1.log"), summary("run-2.log"), summary("run-3-forced.log")
c1 = run1["counts"]
print(f"job: {run1['seconds']} s, peak {run1['peak_rss_mb']} MB, counts {c1}")
check(after["marked"]["nodes"] > before["marked"]["nodes"],
      f"S27 job: marked nodes {before['marked']['nodes']} -> {after['marked']['nodes']}")
check(len(after["finished"]) > 0 and c1["already_finished"] == 0,
      f"S27 job: {len(after['finished'])} BoQs recorded as finished by the first run")
# Every BoQ the job can read is one with a current committed data sheet; the rest of the env's BoQs have none.
check(len(after["finished"]) == rerun["committed_boqs"] and not c1["skipped"],
      f"S27 job: it finished all {rerun['committed_boqs']} BoQs with a committed data sheet and skipped none "
      f"(the env's other {rerun['boqs'] - rerun['committed_boqs']} BoQs have none to mark)")
for d, v in before["entered"].items():
    check(after["entered"][d] == v, f"S29 job: {d} unchanged ({v['count']} rows, same digest)")
for boq, nodes in before["nodes"].items():
    was = {(n["sheet"], n["source_row_number"]): n for n in nodes}
    now = {(n["sheet"], n["source_row_number"]): n for n in after["nodes"][boq]}
    changed_unmarked, not_copy, moved = [], [], []
    for key, n in was.items():
        m = now[key]
        figures = [k for k in n if k not in ("sheet", "source_row_number", "merged_into_row")]
        if not m["merged_into_row"]:
            if any(float(m[f] or 0) != float(n[f] or 0) for f in figures):
                changed_unmarked.append(n["source_row_number"])
            continue
        top = was.get((n["sheet"], m["merged_into_row"]), {})
        for f in figures:
            old, new = float(n[f] or 0), float(m[f] or 0)
            if new != old and new != 0.0:
                moved.append((n["source_row_number"], f))
            # The spec zeroes only the parser's copy of the top row's figure: a zeroed value equal to the top's
            # before the job. A value a person typed (it differs from the top's) is kept.
            elif new == 0.0 and old != 0.0 and old != float(top.get(f) or 0):
                not_copy.append((n["source_row_number"], f, old, top.get(f)))
    marked = sum(1 for n in after["nodes"][boq] if n["merged_into_row"])
    check(not changed_unmarked, f"S28 job {boq}: no figure of an unmarked row changed (changed: {changed_unmarked})")
    check(not moved, f"S28 job {boq}: no figure on its {marked} marked rows took a new non-zero value ({moved[:5]})")
    check(not not_copy, f"S28 job {boq}: every figure it zeroed on a marked row was a copy of its top row's "
                        f"(zeroed a value of its own: {not_copy[:5]})")
    if boq in BRIEF_MARKS:
        check(marked == BRIEF_MARKS[boq], f"S32 job {boq}: {marked} rows marked, the brief's {BRIEF_MARKS[boq]}")
work = {k: run3["counts"][k] for k in ("marked", "unmarked", "freed", "kept")}
check(not any(work.values()), f"S31 job forced rerun (its BoQs read again): marks, unmarks, frees and keeps nothing "
                              f"({work})")
# A plain second run reads nothing, so it proves only that the job resumes; the forced rerun is the real second pass.
check(run2["counts"]["already_finished"] == len(after["finished"]) and not any(run2["counts"][k] for k in work),
      f"S31 job second run: resumes, skipping all {len(after['finished'])} finished BoQs")
for key in ("entered", "marked", "nodes"):
    check(rerun[key] == after[key], f"S31 job: after both reruns, {key} is as the first run left it")



def db_read(boq: str, *fetch_to: str) -> dict:
    text = subprocess.run([str(DEVENV), "script", a.task, str(BIN / "boq_merged_rows_download_db.py"), boq,
                           *fetch_to], capture_output=True, text=True, check=True).stdout
    line = next(ln for ln in text.splitlines() if ln.startswith("DOWNLOAD "))
    return json.loads(line[len("DOWNLOAD "):])


download_db = {}
# The task env's own tmp/, on the host and as the container mounts it (devenv.sh: BENCHES=/workspace/development/benches).
bench_tmp_host = benches() / a.task / "tmp"
bench_tmp_container = f"/workspace/development/benches/{a.task}/tmp"
for boq in a.download:
    download_db[boq] = db_read(boq, bench_tmp_container)

SCAN_JS = """() => {
  const rows = [...document.querySelectorAll('tr')];
  const header = rows.find(r => [...r.querySelectorAll('th')].some(th => th.innerText.includes('Excel')));
  if (!header) return {headers: [], rows: {}};
  const hs = [...header.querySelectorAll('th')].map(th => th.innerText.trim().replace(/\\s+/g, ' '));
  const ex = hs.findIndex(h => h.includes('Excel'));
  const fig = hs.map((h, i) => [h, i]).filter(([h]) => /rate|amount|qty|quantity/i.test(h));
  const out = {};
  for (const r of rows) {
    const tds = [...r.querySelectorAll('td')];
    if (tds.length !== hs.length) continue;
    const m = (tds[ex].innerText || '').match(/\\d+/);
    if (!m) continue;
    const lock = r.querySelector('[aria-label^="Merged with row"]');
    out[m[0]] = {lock: lock ? lock.getAttribute('aria-label') : null, title: tds[ex].getAttribute('title'),
                 figures: Object.fromEntries(fig.map(([h, i]) => [h, (tds[i].innerText || '').trim()]))};
  }
  let el = header;
  while (el && !(el.scrollHeight > el.clientHeight + 5 && /auto|scroll/.test(getComputedStyle(el).overflowY))) el = el.parentElement;
  return {headers: hs, rows: out, scroller: !!el};
}"""
SCROLL_JS = """() => {
  const header = [...document.querySelectorAll('tr')].find(r => [...r.querySelectorAll('th')].some(th => th.innerText.includes('Excel')));
  let el = header;
  while (el && !(el.scrollHeight > el.clientHeight + 5 && /auto|scroll/.test(getComputedStyle(el).overflowY))) el = el.parentElement;
  if (!el) { const before = window.scrollY; window.scrollBy(0, window.innerHeight * 0.7); return window.scrollY > before; }
  const before = el.scrollTop; el.scrollTop += el.clientHeight * 0.7; return el.scrollTop > before;
}"""


def open_hub(page, project: str, title: str) -> None:
    sidebar(page, "Projects")
    search = page.get_by_role("textbox", name="Search by Project Name...")
    search.fill(project.strip()[:20])
    # A real project's name can hold runs of spaces and tabs, which an accessible name collapses to one space.
    link = page.get_by_role("link", name=re.compile("^" + r"\s+".join(map(re.escape, project.split()))))
    try:
        link.first.wait_for(timeout=8_000)
    except Exception:  # not Won yet: the list's other tab, which starts with an empty search
        page.get_by_role("tab", name=re.compile(r"^Tendering Projects")).click()
        search.fill(project.strip()[:20])
    link.first.click()
    # A Won project's tab reads "BoQ", a tendering project's "BOQs".
    page.get_by_role("button", name=re.compile(r"^BoQ", re.I)).first.click()
    row = page.get_by_role("row").filter(has_text=re.compile(r"\s+".join(map(re.escape, title.split()))))
    row.first.wait_for(timeout=30_000)
    row.first.get_by_role("button", name="Edit BoQ").click()
    page.get_by_role("button", name="Export", exact=True).wait_for(timeout=30_000)


def scan_grid(page, out: Path, slug: str) -> dict:
    """Every row of the virtualised grid, scrolled top to bottom; a screenshot where the first lock shows."""
    rows: dict = {}
    headers: list = []
    shot = False
    for _ in range(400):
        got = page.evaluate(SCAN_JS)
        headers = headers or got["headers"]
        rows.update(got["rows"])
        if not shot and any(v["lock"] for v in got["rows"].values()):
            save(page, out, f"lock-{slug}-2-first-merged")
            shot = True
        if not page.evaluate(SCROLL_JS):
            break
        page.wait_for_timeout(150)
    rows.update(page.evaluate(SCAN_JS)["rows"])
    return {"headers": headers, "rows": {int(k): v for k, v in rows.items()}}


def lock_text(top: int) -> str:
    return f"Merged with row {top} in the client's file. Price it on row {top}."


def compare(boq: str, kind: str, path: Path, response: dict, note_text: str) -> None:
    """Run `boq_merged_rows_download_check.py` in the env on the saved file; its lines are this walk's checks."""
    stem = f"{boq}-{kind}"
    files = {"db": f"{stem}-db.json", "xlsx": f"{stem}.xlsx", "response": f"{stem}-response.json",
             "note": f"{stem}-note.txt"}
    (bench_tmp_host / files["db"]).write_text(json.dumps(download_db[boq], default=str))
    (bench_tmp_host / files["response"]).write_text(json.dumps(response, default=str))
    (bench_tmp_host / files["note"]).write_text(note_text)
    shutil.copy(path, bench_tmp_host / files["xlsx"])
    args = [f"{bench_tmp_container}/{files[k]}" for k in ("db", "xlsx", "response", "note")]
    run = subprocess.run([str(DEVENV), "script", a.task, str(BIN / "boq_merged_rows_download_check.py"), *args, kind],
                         capture_output=True, text=True)
    lines = [ln for ln in run.stdout.splitlines() if ln.startswith(("seen ", "FAILED "))]
    check(run.returncode == 0 and bool(lines),
          f"S21-S26 {kind} {boq}: the cell comparison ran to the end ({len(lines)} checks, exit {run.returncode}"
          f"{': ' + run.stderr.strip().splitlines()[-1] if run.returncode and run.stderr.strip() else ''})")
    for ln in lines:
        check(ln.startswith("seen"), ln.split(" ", 1)[1].strip())
    # Inputs copied into this task env's own tmp/ for the run; the evidence folder keeps the file and response.
    for name in files.values():
        (bench_tmp_host / name).unlink()


def download(page, out: Path, boq: str, kind: str) -> None:
    db = download_db[boq]
    open_hub(page, db["project"], db["title"])
    page.get_by_role("button", name="Export", exact=True).click()  # not a card's "Export CSV"
    item = "Download priced tender with BCS" if kind == "bcs" else "Download priced tender"
    page.get_by_role("menuitem", name=item, exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name=re.compile(r"^Download \d+ sheet")).wait_for(timeout=15_000)
    save(page, out, f"dl-{boq}-{kind}-1-dialog")
    method = "export_priced_workbook_with_bcs" if kind == "bcs" else "export_priced_workbook"
    with page.expect_response(lambda r: r.url.endswith(method), timeout=300_000) as resp_info, \
            page.expect_download(timeout=300_000) as dl_info:
        dialog.get_by_role("button", name=re.compile(r"^Download \d+ sheet")).click()
    response = resp_info.value.json().get("message", {})
    path = out / f"{boq}-{kind}-{dl_info.value.suggested_filename}"
    dl_info.value.save_as(str(path))
    title = "Internal priced tender downloaded" if kind == "bcs" else "Priced tender downloaded"
    note = page.get_by_role("alertdialog").filter(has_text=title)
    note.wait_for(timeout=30_000)
    save(page, out, f"dl-{boq}-{kind}-2-result")
    note_text = note.inner_text()
    response.pop("content_base64", None)
    (out / f"dl-{boq}-{kind}-response.json").write_text(json.dumps(response, indent=1, default=str))
    check(path.stat().st_size > 0, f"S21 {kind} {boq}: the browser saved {path.name} ({path.stat().st_size} bytes)")
    compare(boq, kind, path, response, note_text)
    note.get_by_role("button", name="OK").click()


with session(a.task, a.user, a.password) as (page, out):
    for name in ("snap-0-before.json", "snap-1-after.json", "snap-2-rerun.json"):
        shutil.copy(job / name, out / name)
    for boq, db in download_db.items():
        (out / f"db-download-{boq}.json").write_text(json.dumps(db, indent=1, default=str))
    page.set_viewport_size({"width": 1920, "height": 1080})

    # ── S27, S28, S32: the locks on screen ──
    names = {}
    for spec in a.lock:
        boq = spec.split(":", 1)[0]
        names[boq] = download_db.get(boq) or db_read(boq)
        (out / f"db-lock-{boq}.json").write_text(json.dumps(names[boq], indent=1, default=str))
    for spec in a.lock:
        boq, sheet = spec.split(":", 1)
        info = names[boq]
        db_sheet = next(s for s in info["sheets"] if s["sheet"] == sheet)
        merged = {int(k): v for k, v in db_sheet["merged"].items()}
        open_hub(page, info["project"], info["title"])
        page.get_by_role("button", name="Tendering").first.click()
        page.get_by_role("tab", name=sheet.strip()).first.wait_for(timeout=60_000)
        tab = page.get_by_role("tab", name=sheet.strip()).first
        if tab.get_attribute("data-state") != "active":
            tab.click()
        page.locator("tr th", has_text="Excel").first.wait_for(timeout=60_000)
        page.wait_for_timeout(1500)
        slug = re.sub(r"\W+", "-", f"{boq}-{sheet}").strip("-")
        save(page, out, f"lock-{slug}-1-top")
        grid = scan_grid(page, out, slug)
        (out / f"lock-{slug}-scan.json").write_text(json.dumps(grid, indent=1))
        rows = grid["rows"]
        locked = {r: v for r, v in rows.items() if v["lock"]}
        missing = sorted(set(merged) - set(rows))
        check(not missing, f"S27 lock {boq} {sheet!r}: all {len(merged)} marked rows were found on screen ({missing[:5]})")
        check(set(locked) == set(merged) & set(rows),
              f"S27 lock {boq} {sheet!r}: the locked rows are exactly the job's {len(merged)} marked rows "
              f"(extra {sorted(set(locked) - set(merged))[:5]}, missing {sorted(set(merged) - set(locked))[:5]})")
        wrong_hover = [r for r, top in merged.items() if r in rows and rows[r]["title"] != lock_text(top)]
        check(not wrong_hover, f"S27 lock {boq} {sheet!r}: each lock's hover text names its top row ({wrong_hover[:5]})")
        # Rate and amount always show blank on a merged row; its Total Quantity shows only when it is the row's own
        # (#1773 Q2), i.e. the qty the job left on the node (a copy it zeroed shows blank).
        stored_qty = {n["source_row_number"]: float(n["qty"] or 0) for n in after["nodes"].get(boq, [])
                      if n["sheet"] == db_sheet["boq_sheet"]}
        shown = [(r, h, t) for r in merged if r in rows for h, t in rows[r]["figures"].items()
                 if t and re.search(r"rate|amount", h, re.I)]
        check(not shown, f"S28 lock {boq} {sheet!r}: no rate or amount (kept or copied) shows on a merged row ({shown[:5]})")
        qty_wrong, own = [], 0
        for r in (r for r in merged if r in rows):
            for h, t in rows[r]["figures"].items():
                if "Total Quantity" not in h:
                    continue
                want = stored_qty.get(r, 0.0)
                own += bool(want)
                if (float(t.replace(",", "")) if t else 0.0) != want or (want == 0.0 and t):
                    qty_wrong.append((r, t, want))
        check(not qty_wrong, f"S28 lock {boq} {sheet!r}: a merged row's Total Quantity shows its own stored qty, else "
                             f"blank ({own} own, {len(merged) - own} blank; wrong {qty_wrong[:5]})")

    # ── S21-S26, S32: both downloads ──
    for boq in a.download:
        for kind in ("client", "bcs"):
            download(page, out, boq, kind)

# The fetched originals are copied to the job folder, beside the snapshots; the env's tmp/ keeps them, so a rerun
# fetches nothing again.
for db in download_db.values():
    src = bench_tmp_host / Path(db["original"]).name
    if src.exists():
        shutil.copy(src, job / src.name)

if misses:
    print(f"\n{len(misses)} miss(es)")
    sys.exit(1)
print("\nall seen")
