"""Walk branch hod/location-per-zone (3 commits on develop 1c25e7fa6) on the LOCALHOST site, which runs the branch.

  c1  Completion Certificate print: the Defects Liability Period's from / to dates are bold.
  c2  Handover documents: a Location box per zone on the five zone documents that print a LOCATION row
      (Inventory, Attic Stock, Key List, Maintenance, Warranty), filled in with the project's address; a typed
      address prints on that zone's sheet; the Completion Certificate has no box.
  c3  Documents saved before the box print the project's address as before.
  c4  Tests and docs: the three test sets run in the frappe container, and the docs hold the rules (shown as an
      evidence page: the runs' own output and the doc text, read from this checkout).

    WALK_PW=<pmo pw> WALK_ADMIN_PW=<admin pw> python3 .claude/skills/pr-walk/bin/walk_branch_hod_location_per_zone.py \
        <out dir under development/> --pmo <email> --admin <email> --head <commit>

Localhost has no develop instance, so the before side is a server render of develop's print format on the same
localhost row (c1, read-only), and the dialog's before (no Location box) is not walked on a screen.
Writes: c2 saves a typed Location on zone 2 of one 2-zone Inventory List that is already Done, then puts the row's
form_data, status, modified and modified_by back from the snapshot taken at the start (and checks it). The
Version row the save adds stays.

Poppler runs in the frappe container: put shims on PATH that `docker exec` it, and keep <out dir> under
development/ so the container sees the same files.
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[1] / "verify" / "bin"))
sys.path.insert(0, str(HERE))
from drive import session, sidebar  # noqa: E402
from record import Walk, pin  # noqa: E402

HOST_DEV = "/Users/nirmaan001/nirmaan/frappe_docker/development"
CONT_DEV = "/workspace/development"
CONTAINER = "frappe_docker_devcontainer-frappe-1"

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--pmo", required=True)
ap.add_argument("--admin", required=True)
ap.add_argument("--head", required=True)
ap.add_argument("--base", default="http://localhost:8080")
a = ap.parse_args()
PW = {"pmo": os.environ["WALK_PW"], "admin": os.environ["WALK_ADMIN_PW"]}
out = Path(a.out).resolve()
assert str(out).startswith(HOST_DEV), "out dir must be under development/ (poppler runs in the container)"
os.environ["VERIFY_OUT"] = str(out / "drive")
VIEW = {"width": 1366, "height": 860}
PMO, ADMIN = "PMO Executive", "Admin"
USER = {PMO: a.pmo, ADMIN: a.admin}
TYPED = "Plot 12, SIPCOT Industrial Park, Hosur, Tamil Nadu-635126 (walk test)"

w = Walk(out, pr={"number": "hod/location-per-zone", "title": "HOD: a Location per zone; bold DLP dates on the "
                  "Completion Certificate", "url": "", "author": "", "head": a.head, "base": "1c25e7fa6"},
         envs={"after": "localhost (branch hod/location-per-zone)",
               "before": "develop's print format, rendered on localhost (c1 only)"},
         data_note="Localhost site (a production copy in tester use). Localhost runs the branch, so the before "
                   "side of c1 is a server render of develop's \"HOD Document\" print format on the same row; "
                   "c2's before (no Location box) is not shown on a screen.")

w.change("c1", "1 · Completion Certificate: the DLP dates print in bold",
         "In the Completion Certificate, the Defects Liability Period sentence prints its from and to dates in bold "
         "(before: regular). The fixture and the repo copy hod-document.html are the same HTML.")
w.change("c2", "2 · A Location box per zone on five handover documents",
         "Inventory List, Attic Stock List, Key List, Maintenance Checklist and Equipment Warranty show a Location "
         "box (\"Location of <zone>\" with two or more zones), filled in with the project's address. A typed address "
         "is saved on that zone only and prints in that zone's LOCATION row; an untouched zone stores nothing and "
         "prints the project's address. The Completion Certificate has no box.")
w.change("c3", "3 · Documents saved before the box print as before",
         "A zone with no saved location prints the project's address, as develop did, on every existing row.")
w.change("c4", "4 · Tests and docs",
         "api/hod/test_print_context.py (8 tests: the zone's Location in the printed header, the fixture equals "
         "hod-document.html, the DLP dates in <b>) passes, with the Location tests of the feature commit "
         "(services/hod/test_zones.py, hodZones.test.ts). The HOD plan has the owner rulings of 2026-12-04/05 "
         "(zones, a zone's Location saved only when it differs, bold names and DLP dates, three copies of the print "
         "format) and build phase 6; GLOSSARY.md has Zone (of a handover document) and Location (of a zone).")

# ---------------------------------------------------------------- DB (localhost, through the container)

PRE = ("import os, sys, json\nos.chdir('/workspace/development/frappe-bench/sites')\nimport frappe\n"
       "frappe.init(site='localhost'); frappe.connect()\n")
NEXT = {"n": 0}


def db(name: str, code: str, *args: str):
    NEXT["n"] += 1
    tag = f"{NEXT['n']:02d}-{name}"
    src = out / "db" / f"{tag}.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(PRE + code + "\nfrappe.destroy()\n")
    cont = str(src).replace(HOST_DEV, CONT_DEV)
    res = subprocess.run(["docker", "exec", "-w", f"{CONT_DEV}/frappe-bench", CONTAINER, "env/bin/python", "-I", cont,
                          *args], capture_output=True, text=True, timeout=600)
    (out / "db" / f"{tag}.txt").write_text(res.stdout + res.stderr)
    line = next((ln for ln in res.stdout.splitlines() if ln.startswith("JSON ")), None)
    if line is None:
        raise RuntimeError(f"{tag} printed no JSON:\n{res.stdout[-800:]}\n{res.stderr[-800:]}")
    return json.loads(line[5:])


FACTS = r'''
a = json.loads(sys.argv[1])
S = lambda q, *p: frappe.db.sql(q, p, as_dict=1)
from nirmaan_stack.api.hod.project_info import project_info, as_dict
from nirmaan_stack.api.hod.print_context import hod_print_context
from nirmaan_stack.services.hod import zones
def row(where, *p):
    r = S(f"""select d.name, d.document, d.project, p.project_name, d.hod_system, d.status, d.form_data::text fd,
        d.modified, d.modified_by from "tabProject HOD Document" d join "tabProjects" p on p.name=d.project
        where d.disabled=0 and {where} order by d.modified desc limit 1""", *p)
    if not r:
        return None
    x = r[0]
    x["form"] = json.loads(x["fd"]) if x["fd"] else {}
    x["location"] = project_info(x["project"])["location"]
    return x
f = {}
# c1: a Completion Certificate without zones that has a commissioning date (so the DLP dates print).
f["cc"] = row("d.document='completion_certificate' and d.form_data::text like '%%commissioning_date%%' "
              "and d.form_data::text not like '%%zoneWise%%'")
if f["cc"]:
    ctx = hod_print_context(frappe.get_doc("Project HOD Document", f["cc"]["name"]))
    z = (ctx.get("zones") or [ctx])[0]
    f["cc"]["dlp_from"], f["cc"]["dlp_to"] = z.get("dlp_from") or ctx.get("dlp_from"), z.get("dlp_to") or ctx.get("dlp_to")
# c2 / c3: an Inventory List without zones, filled; and one with 2+ zones, Done, no zone location yet.
f["inv1"] = row("d.document='inventory_list' and coalesce(d.form_data::text,'') like '%%materials%%' "
                "and d.form_data::text not like '%%zoneWise%%' and d.form_data::text not like '%%\"location\":%%'")
f["inv2"] = row("d.document='inventory_list' and d.status='Done' and d.form_data::text like '%%zoneWise%%' "
                "and d.form_data::text not like '%%\"location\":%%'")
if f["inv2"]:
    f["inv2"]["labels"] = [z["label"] for z in zones.zone_forms(f["inv2"]["form"])]
    # The other documents of the same package, for the box check.
    f["siblings"] = {r.document: r.name for r in S("""select name, document from "tabProject HOD Document"
        where project=%s and hod_system=%s and disabled=0""", f["inv2"]["project"], f["inv2"]["hod_system"])}
    # What each sibling's Location box shows on open (zone 1): its saved text, else the project's address.
    f["sib_shown"] = {}
    for k, n in f["siblings"].items():
        fd = as_dict(frappe.db.get_value("Project HOD Document", n, "form_data"))
        z1 = (zones.zone_forms(fd) or [{"form": {}}])[0]["form"]
        typed = z1.get("location")
        f["sib_shown"][k] = {"typed": isinstance(typed, str), "shown": typed if isinstance(typed, str) else f["inv2"]["location"]}
frappe.set_user(a["pmo"])
f["pmo_sees"] = {k: len(frappe.get_list("Project HOD Document", filters={"name": f[k]["name"]}))
                 for k in ("cc", "inv1", "inv2") if f.get(k)}
frappe.set_user("Administrator")
print("JSON " + json.dumps(f, default=str))
'''

OLD_ROWS = r'''
from nirmaan_stack.api.hod.project_info import project_info, as_dict
from nirmaan_stack.api.hod.print_context import _zone_parts
from nirmaan_stack.services.hod import zones
from types import SimpleNamespace
LOCATED = ("inventory_list", "attic_stock_list", "key_list", "maintenance_checklist", "equipment_warranty")
rows = frappe.db.sql("""select name, project, document, form_data::text fd from "tabProject HOD Document"
    where document in %s""", (LOCATED,), as_dict=1)
sysn = SimpleNamespace(display_name="X", warranty_equipment="")
n_zones = typed = same = 0
bad = []
info_of = {}
for r in rows:
    info = info_of.setdefault(r.project, project_info(r.project))
    for z in zones.zone_forms(as_dict(r.fd)):
        n_zones += 1
        if z["form"].get("location"):
            typed += 1
            continue
        # The header's location as the branch prints it (maintenance is built the same way; skip its sheets).
        key = "inventory_list" if r.document == "maintenance_checklist" else r.document
        got = _zone_parts(key, z["form"], info, sysn, None)["header"]["location"]
        if got == info["location"]:
            same += 1
        else:
            bad.append([r.name, got, info["location"]])
print("JSON " + json.dumps({"rows": len(rows), "zones": n_zones, "typed": typed, "same": same, "bad": bad[:5]}))
'''

READ_ROW = r'''
r = frappe.db.sql("""select form_data::text fd, status, modified, modified_by from "tabProject HOD Document"
    where name=%s""", (sys.argv[1],), as_dict=1)[0]
print("JSON " + json.dumps(r, default=str))
'''

RESTORE = r'''
snap = json.loads(open(sys.argv[2]).read())
frappe.db.sql("""update "tabProject HOD Document" set form_data=%s, status=%s, modified=%s, modified_by=%s
    where name=%s""", (snap["fd"], snap["status"], snap["modified"], snap["modified_by"], sys.argv[1]))
frappe.db.commit()
frappe.clear_document_cache("Project HOD Document", sys.argv[1])
r = frappe.db.sql("""select form_data::text fd, status, modified, modified_by from "tabProject HOD Document"
    where name=%s""", (sys.argv[1],), as_dict=1)[0]
print("JSON " + json.dumps(r, default=str))
'''

# c1 before / after, the same way: the print format's HTML rendered by Jinja for the row, then wkhtmltopdf.
RENDER = r'''
from frappe.utils.pdf import get_pdf
doc = frappe.get_doc("Project HOD Document", sys.argv[1])
html = frappe.render_template(open(sys.argv[2]).read(), {"doc": doc})
open(sys.argv[3], "wb").write(get_pdf(html))
print("JSON " + json.dumps({"ok": True, "bytes": len(html)}))
'''


def cpath(p: Path) -> str:
    return str(p).replace(HOST_DEV, CONT_DEV)


FA = db("facts", FACTS, json.dumps({"pmo": a.pmo}))
SNAP: dict = {}
START: dict = {}

# ---------------------------------------------------------------- helpers


def settle(page, ms: int = 1500) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def login(role: str):
    class Ctx:
        def __enter__(self):
            self.cm = session("localhost", USER[role], PW["pmo" if role == PMO else "admin"], base=a.base)
            page, _ = self.cm.__enter__()
            page.set_viewport_size(VIEW)
            return page

        def __exit__(self, *exc):
            return self.cm.__exit__(*exc)
    return Ctx()


def toast_text(page, timeout: int = 20_000) -> str:
    t = page.locator("li[role=status], [data-sonner-toast]").filter(has_text=re.compile(r"\S")).first
    try:
        t.wait_for(timeout=timeout)
        return " ".join(t.inner_text().split())
    except Exception:
        return ""


def norm(s: str) -> str:
    return " ".join((s or "").split())


def open_project(page, cid: str, role: str, doc: dict) -> None:
    sidebar(page, "HOD Tracker")
    settle(page, 2500)
    card = page.get_by_role("heading", name=doc["project_name"].strip(), exact=True)
    card.first.wait_for(timeout=60_000)
    w.step(page, cid, "after", role, USER[role], f"HOD Tracker: open {doc['project_name'].strip()}.", click=card)
    settle(page, 3000)
    tab = page.get_by_role("tab", name=re.compile(rf"^{re.escape(doc['hod_system'])}\b"))
    if tab.count():
        w.step(page, cid, "after", role, USER[role], f"Open the {doc['hod_system']} package.", click=tab.first)
        settle(page, 1500)


def doc_row(page, title: str):
    return page.get_by_role("row").filter(has_text=re.compile(rf"^\s*\d+\s*{re.escape(title)}")).first


def open_dialog(page, cid: str, role: str, title: str):
    row = doc_row(page, title)
    row.wait_for(timeout=60_000)
    edit = row.get_by_role("button", name=re.compile(r"^(Edit|View)$"))
    w.step(page, cid, "after", role, USER[role], f"{title}: Edit.", click=edit)
    dlg = page.get_by_role("dialog").first
    dlg.wait_for(timeout=30_000)
    settle(page, 1200)
    return dlg


def location_box(dlg, label: str | None = None):
    lab = dlg.locator("label").filter(has_text=re.compile(r"^Location( of .+)?$" if label is None
                                                         else rf"^{re.escape(label)}$"))
    return lab, lab.locator("xpath=following-sibling::textarea[1]")


def download(page, cid: str, role: str, title: str, fname: str) -> Path:
    dl = doc_row(page, title).get_by_role("button", name="Download")
    with page.expect_download(timeout=240_000) as d:
        w.step(page, cid, "after", role, USER[role], f"{title}: Download.", click=dl)
    pdf = out / "files" / f"{fname}.pdf"
    pdf.parent.mkdir(exist_ok=True)
    d.value.save_as(str(pdf))
    return pdf


def pages_text(pdf: Path) -> list[str]:
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    n = int(re.search(r"Pages:\s+(\d+)", info).group(1))
    return [norm(subprocess.run(["pdftotext", "-f", str(k), "-l", str(k), str(pdf), "-"], capture_output=True,
                                text=True).stdout) for k in range(1, n + 1)]


def word_box(pdf: Path, word: str, page_no: int = 1) -> dict | None:
    bb = subprocess.run(["pdftotext", "-bbox", "-f", str(page_no), "-l", str(page_no), str(pdf), "-"],
                        capture_output=True, text=True).stdout
    m = next((m for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>', bb)
              if html_lib.unescape(m.group(5)) == word), None)
    if not m:
        return None
    x0, y0, x1, y1 = (float(m.group(i)) for i in range(1, 5))
    return {"x": round(x0 * 1.5) - 6, "y": round(y0 * 1.5) - 6, "w": round((x1 - x0) * 1.5) + 12,
            "h": round((y1 - y0) * 1.5) + 12}


def span_box(pdf: Path, first: str, last: str, page_no: int = 1) -> dict | None:
    """One box from word `first` to the first later word `last` on the same line."""
    a_, b_ = word_box(pdf, first, page_no), None
    if not a_:
        return None
    bb = subprocess.run(["pdftotext", "-bbox", "-f", str(page_no), "-l", str(page_no), str(pdf), "-"],
                        capture_output=True, text=True).stdout
    for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>', bb):
        if html_lib.unescape(m.group(5)).rstrip(".,") == last and abs(float(m.group(2)) * 1.5 - 6 - a_["y"]) < 4:
            b_ = {"x": round(float(m.group(1)) * 1.5) - 6, "w": round((float(m.group(3)) - float(m.group(1))) * 1.5) + 12}
            break
    if not b_:
        return a_
    return {"x": a_["x"], "y": a_["y"], "w": b_["x"] + b_["w"] - a_["x"], "h": a_["h"]}


def show_page(page, cid: str, side: str, role: str, pdf: Path, caption: str, pins: list) -> None:
    stem = str(pdf.with_suffix("")) + f".p{pins[0][0] if pins else 1}"
    page_no = pins[0][0] if pins else 1
    subprocess.run(["pdftoppm", "-f", str(page_no), "-l", str(page_no), "-r", "108", "-jpeg", "-singlefile", str(pdf),
                    stem], check=True)
    for _ in range(20):
        if Path(stem + ".jpg").exists():
            break
        time.sleep(0.2)
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    m = re.search(r"Page size:\s+([\d.]+) x ([\d.]+)", info)
    width, height = round(float(m.group(1)) * 1.5), round(float(m.group(2)) * 1.5)
    # An HTML page holding the image at its own pixel size, in a viewport of that size: Chrome would fit a bare
    # image to the window, and the pins (in image pixels) would then miss.
    holder = Path(stem + ".html")
    holder.write_text(f'<!doctype html><body style="margin:0;background:#fff"><img src="{Path(stem).name}.jpg" '
                      f'width="{width}" height="{height}" style="display:block"></body>')
    tab = page.context.new_page()
    tab.set_viewport_size({"width": width, "height": height})
    tab.goto(holder.resolve().as_uri())
    tab.wait_for_timeout(400)
    w.step(tab, cid, side, role, USER[role], caption,
           pins=[pin(box, text, kind) for (_, box, text, kind) in pins if box])
    tab.close()


def bold_words(pdf: Path, page_no: int = 1) -> list[str]:
    """Text pdftohtml marks bold on a page (it reads the font weight from the PDF)."""
    xml = subprocess.run(["pdftohtml", "-xml", "-i", "-stdout", "-f", str(page_no), "-l", str(page_no), str(pdf)],
                         capture_output=True, text=True).stdout
    return [norm(html_lib.unescape(re.sub(r"<[^>]+>", "", m))) for m in re.findall(r"<b>(.*?)</b>", xml)]


# ---------------------------------------------------------------- c1 bold DLP dates


def c1_after() -> None:
    cc = FA.get("cc")
    if not cc:
        w.status("c1", "not_walked", "no Completion Certificate with a commissioning date on localhost")
        return
    f_, t_ = cc["dlp_from"], cc["dlp_to"]
    w.check("c1", PMO, f"the PMO can see Completion Certificate {cc['name']} ({cc['project_name'].strip()})",
            str(FA["pmo_sees"].get("cc")), FA["pmo_sees"].get("cc") == 1)
    with login(PMO) as page:
        open_project(page, "c1", PMO, cc)
        pdf = download(page, "c1", PMO, "Completion Certificate", "completion-after-app")
        text = pages_text(pdf)[0]
        has = f"from {f_} to {t_}" in text
        bold = bold_words(pdf)
        b_from, b_to = any(f_ in b for b in bold), any(t_ in b for b in bold)
        w.check("c1", "print", f"the sentence reads \"from {f_} to {t_}\"", "found" if has else "missing", has)
        w.check("c1", "print", "both DLP dates are bold in the downloaded PDF (pdftohtml font weight)",
                f"from {'bold' if b_from else 'regular'}, to {'bold' if b_to else 'regular'}", b_from and b_to)
        show_page(page, "c1", "after", PMO, pdf, "The downloaded Completion Certificate, page 1 (rendered as an image).",
                  [(1, span_box(pdf, f_, t_), f"DLP dates {f_} and {t_}: bold.", "info")])
    # Before (develop's print format) and after (the branch's), rendered the same way on the server.
    dev = out / "files" / "hod-document-develop.html"
    dev.parent.mkdir(exist_ok=True)
    fx = subprocess.run(["git", "-C", str(ROOT), "show", "1c25e7fa6:nirmaan_stack/fixtures/print_format.json"],
                        capture_output=True, text=True, check=True).stdout
    dev.write_text(next(r["html"] for r in json.loads(fx) if r["name"] == "HOD Document"))
    br = out / "files" / "hod-document-branch.html"
    br.write_text((ROOT / "frontend/src/pages/HandoverDocuments/print-formats/hod-document.html").read_text())
    res = {}
    for side, src in (("before", dev), ("after", br)):
        pdf = out / "files" / f"completion-{side}-server.pdf"
        db(f"render-{side}", RENDER, cc["name"], cpath(src), cpath(pdf))
        for _ in range(20):
            if pdf.exists():
                break
            time.sleep(0.3)
        bold = bold_words(pdf)
        res[side] = {"pdf": pdf, "text": pages_text(pdf), "from": any(f_ in b for b in bold), "to": any(t_ in b for b in bold)}
    b, x = res["before"], res["after"]
    w.check("c1", "print", "develop's format (server render): the DLP dates are regular",
            f"from {'bold' if b['from'] else 'regular'}, to {'bold' if b['to'] else 'regular'}",
            not b["from"] and not b["to"], kind="info")
    w.check("c1", "print", "the branch's format (same render): bold", f"from {'bold' if x['from'] else 'regular'}, to "
            f"{'bold' if x['to'] else 'regular'}", x["from"] and x["to"])
    w.check("c1", "print", "the words are the same before and after (only the weight changed)",
            "identical" if b["text"] == x["text"] else "text differs", b["text"] == x["text"])
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p_:
        br_ = p_.chromium.launch()
        page = br_.new_context().new_page()
        show_page(page, "c1", "before", PMO, b["pdf"], "Before: develop's \"HOD Document\" format rendered on the server "
                  "for the same row (localhost runs the branch; no develop screen).",
                  [(1, span_box(b["pdf"], f_, t_), "DLP dates in regular weight.", "info")])
        br_.close()


# ---------------------------------------------------------------- c2 / c3 Location box


TITLES = {"inventory_list": "Inventory List / Asset List", "attic_stock_list": "Attic Stock List",
          "key_list": "Key List", "maintenance_checklist": "Maintenance Checklist",
          "equipment_warranty": "Equipment Warranty", "completion_certificate": "Completion Certificate"}


def close_dialog(page, dlg) -> None:
    btn = dlg.get_by_role("button", name=re.compile(r"^(Cancel|Close)$"))
    btn.first.click()
    dlg.wait_for(state="hidden", timeout=20_000)
    settle(page, 600)


def c23_single() -> None:
    """A document without zones: the box reads "Location", holds the project's address; the print shows it."""
    d = FA.get("inv1")
    if not d:
        w.status("c3", "not_walked", "no filled Inventory List without zones on localhost")
        return
    with login(PMO) as page:
        open_project(page, "c2", PMO, d)
        dlg = open_dialog(page, "c2", PMO, TITLES["inventory_list"])
        lab, box = location_box(dlg, "Location")
        val = box.input_value() if box.count() else "(no box)"
        w.check("c2", PMO, "Inventory List without zones: a box labelled \"Location\" holding the project's address",
                f"label {lab.count()}, value {val!r}", lab.count() == 1 and norm(val) == norm(d["location"]))
        hint = dlg.get_by_text("Change it when this document is at another address. Left empty, the project address prints.")
        w.check("c2", PMO, "its line: \"Change it when this document is at another address. Left empty, the project "
                "address prints.\"", f"{hint.count()} found", hint.count() == 1, kind="should")
        w.step(page, "c2", "after", PMO, a.pmo, "Inventory List (no zones): the Location box beside the date, with the "
               "project's address.", pins=[pin(box, "Location = the project's address.", "info")])
        close_dialog(page, dlg)
        pdf = download(page, "c3", PMO, TITLES["inventory_list"], "inventory-single-after")
        text = pages_text(pdf)[0]
        ok = norm(d["location"]) in text
        w.check("c3", "print", f"{d['name']} (no saved location) prints the project's address in its LOCATION row",
                "found" if ok else f"missing; page 1 reads: {text[:160]}", ok)
        show_page(page, "c3", "after", PMO, pdf, "The downloaded Inventory List (saved before the box), page 1.",
                  [(1, word_box(pdf, "LOCATION"), "LOCATION: the project's address, as before.", "info")])


def c2_boxes() -> None:
    """Every zone document of one package: the box on the five, none on the Completion Certificate."""
    d = FA.get("inv2")
    sib = FA.get("siblings") or {}
    if not d:
        return
    with login(PMO) as page:
        open_project(page, "c2", PMO, d)
        for key in ("attic_stock_list", "key_list", "maintenance_checklist", "equipment_warranty",
                    "completion_certificate"):
            if key not in sib:
                w.check("c2", "data", f"{TITLES[key]} exists on {d['project_name'].strip()} › {d['hod_system']}",
                        "not on this package", False, kind="info")
                continue
            dlg = open_dialog(page, "c2", PMO, TITLES[key])
            lab, box = location_box(dlg)
            n = lab.count()
            if key == "completion_certificate":
                w.check("c2", PMO, "the Completion Certificate has no Location box", f"{n} found", n == 0)
                w.step(page, "c2", "after", PMO, a.pmo, "Completion Certificate: no Location box (it prints no address).",
                       pins=[pin(dlg.get_by_role("heading").first, f"No Location box ({n} found).", "info")])
            else:
                val = box.input_value() if n else ""
                exp = FA["sib_shown"][key]
                what = ("the Location already saved on this row (typed before this walk)" if exp["typed"]
                        else "the project's address")
                w.check("c2", PMO, f"{TITLES[key]}: a Location box showing {what}",
                        f"{n} box, value {val[:60]!r}", n == 1 and norm(val) == norm(exp["shown"]))
                note = ("Location = the text saved on this row before the walk"
                        + (f" (\"{norm(exp['shown'])[:40]}\")" if exp["typed"] else "") + "."
                        if exp["typed"] else "Location = the project's address.")
                pins = [pin(box if n else dlg.get_by_role("heading").first, note if n else "No Location box.",
                            "info" if n else "must")]
                w.step(page, "c2", "after", PMO, a.pmo, f"{TITLES[key]}: the Location box.", pins=pins)
            close_dialog(page, dlg)


def c2_zones() -> None:
    """Two zones: type an address on zone 2, save, print; zone 1 keeps the project's."""
    d = FA.get("inv2")
    if not d:
        w.check("c2", "data", "an Inventory List with 2+ zones, Done, no zone location", "none on localhost", False,
                kind="info")
        return
    z1, z2 = d["labels"][0], d["labels"][1]
    w.check("c2", PMO, f"the PMO can see Inventory List {d['name']} ({d['project_name'].strip()})",
            str(FA["pmo_sees"].get("inv2")), FA["pmo_sees"].get("inv2") == 1)
    SNAP.update(db("snapshot", READ_ROW, d["name"]))
    (out / "db" / "snapshot.json").write_text(json.dumps(SNAP))
    try:
        with login(PMO) as page:
            open_project(page, "c2", PMO, d)
            dlg = open_dialog(page, "c2", PMO, TITLES["inventory_list"])
            lab1, box1 = location_box(dlg, f"Location of {z1}")
            v1 = box1.input_value() if box1.count() else "(no box)"
            w.check("c2", PMO, f"zone {z1}: \"Location of {z1}\" with the project's address",
                    f"label {lab1.count()}, value {v1[:60]!r}", lab1.count() == 1 and norm(v1) == norm(d["location"]))
            tab2 = dlg.get_by_role("button", name=z2, exact=True)
            w.step(page, "c2", "after", PMO, a.pmo, f"Two zones; {z1} open: \"Location of {z1}\" holds the project's "
                   f"address. Open zone {z2}.", click=tab2, pins=[pin(box1, f"Location of {z1}.", "info")])
            settle(page, 800)
            lab2, box2 = location_box(dlg, f"Location of {z2}")
            box2.fill(TYPED)
            settle(page, 300)
            done = dlg.get_by_role("button", name="Mark as Done")
            w.step(page, "c2", "after", PMO, a.pmo, f"Zone {z2}: a different address typed. Mark as Done.", click=done,
                   pins=[pin(box2, f"Typed: {TYPED}", "info")])
            dlg.wait_for(state="hidden", timeout=60_000)
            toast = toast_text(page)
            settle(page, 1500)
            r = db("saved", READ_ROW, d["name"])
            saved = json.loads(r["fd"])
            zs = saved.get("zones") or []
            locs = [z.get("location") for z in zs]
            w.check("c2", "data", f"saved: zone {z2} holds the typed address, zone {z1} no location",
                    f"locations {locs}; toast {toast[:80]!r}", len(zs) >= 2 and locs[0] is None and locs[1] == TYPED)
            before = json.loads(SNAP["fd"])
            strip = lambda z: {k: v for k, v in z.items() if k != "location"}  # noqa: E731
            same = [strip(z) for z in zs] == [strip(z) for z in before.get("zones") or []] and \
                {k: v for k, v in saved.items() if k != "zones"} == {k: v for k, v in before.items() if k != "zones"}
            w.check("c2", "data", "nothing else in the form changed", "same" if same else "other keys changed", same)
            pdf = download(page, "c2", PMO, TITLES["inventory_list"], "inventory-zones-after")
            per = pages_text(pdf)
            p1 = next((k + 1 for k, t in enumerate(per) if f"ZONE {z1}" in t or (z1 in t and "ZONE" in t)), None)
            p2 = next((k + 1 for k, t in enumerate(per) if f"ZONE {z2}" in t or (z2 in t and "ZONE" in t)), None)
            ok1 = bool(p1) and norm(d["location"]) in per[p1 - 1] and norm(TYPED) not in per[p1 - 1]
            ok2 = bool(p2) and norm(TYPED) in per[p2 - 1]
            w.check("c2", "print", f"zone {z1}'s sheet prints the project's address", f"page {p1}: "
                    f"{'project address' if ok1 else 'not the project address'}", ok1)
            w.check("c2", "print", f"zone {z2}'s sheet prints the typed address", f"page {p2}: "
                    f"{'typed address' if ok2 else 'typed address missing'}", ok2)
            if p1:
                show_page(page, "c2", "after", PMO, pdf, f"The downloaded Inventory List, page {p1}: zone {z1}.",
                          [(p1, word_box(pdf, "LOCATION", p1), "LOCATION: the project's address.", "info")])
            if p2:
                show_page(page, "c2", "after", PMO, pdf, f"Page {p2}: zone {z2}, its own sheet.",
                          [(p2, word_box(pdf, "LOCATION", p2), "LOCATION: the typed address.", "info")])
            # Reopen: the typed address is still there.
            dlg = open_dialog(page, "c2", PMO, TITLES["inventory_list"])
            dlg.get_by_role("button", name=z2, exact=True).click()
            settle(page, 600)
            _, box2 = location_box(dlg, f"Location of {z2}")
            v2 = box2.input_value() if box2.count() else ""
            w.check("c2", PMO, f"reopened: zone {z2} shows the typed address", repr(v2[:70]), v2 == TYPED)
            w.step(page, "c2", "after", PMO, a.pmo, f"Reopened, zone {z2}: the typed address is kept.",
                   pins=[pin(box2, "Saved and shown again.", "info")])
            close_dialog(page, dlg)
    finally:
        back = db("restore", RESTORE, d["name"], cpath(out / "db" / "snapshot.json"))
        same = all(str(back[k]) == str(SNAP[k]) for k in ("fd", "status", "modified", "modified_by"))
        w.check("c2", "data", f"{d['name']} put back as it was (form_data, status, modified, modified_by)",
                "DIFF: 0" if same else "differs", same, kind="must")


def c2_admin() -> None:
    """Admin sees the same box (the walk does not save as Admin)."""
    d = FA.get("inv1")
    if not d:
        return
    with login(ADMIN) as page:
        open_project(page, "c2", ADMIN, d)
        dlg = open_dialog(page, "c2", ADMIN, TITLES["inventory_list"])
        lab, box = location_box(dlg, "Location")
        val = box.input_value() if box.count() else ""
        w.check("c2", ADMIN, "Admin: the same Location box with the project's address", f"{lab.count()} box",
                lab.count() == 1 and norm(val) == norm(d["location"]), kind="should")
        w.step(page, "c2", "after", ADMIN, a.admin, "As Admin: the Inventory List's Location box.",
               pins=[pin(box if box.count() else dlg.get_by_role("heading").first, "Same box for Admin.", "info")])
        close_dialog(page, dlg)


def c3_rows(end: bool = False) -> None:
    r = db("old-rows-end" if end else "old-rows", OLD_ROWS)
    if end:
        st = START["c3"]
        w.check("c3", "data", "after the walk's restore: the same zones and typed Locations as at the start, every "
                "untyped zone still printing the project's address", f"start {st['zones']} zones / {st['typed']} typed; "
                f"end {r['zones']} zones / {r['typed']} typed, {r['same']} same, {len(r['bad'])} different",
                not r["bad"] and r["typed"] == st["typed"] and r["zones"] == st["zones"] and
                r["same"] == r["zones"] - r["typed"])
        return
    START["c3"] = r
    w.check("c3", "data", "every zone of the five documents with no saved location prints the project's address "
            "(what develop printed)", f"{r['rows']} rows, {r['zones']} zones, {r['typed']} with a typed location "
            f"(skipped), {r['same']} same, {len(r['bad'])} different {r['bad']}",
            not r["bad"] and r["same"] == r["zones"] - r["typed"])
    w.check("c3", "data", "zones that already held a typed Location before this walk (left as they are)",
            str(r["typed"]), True, kind="info")


# ---------------------------------------------------------------- c4 tests and docs

TESTS = [
    ("test_print_context", ["bench", "--site", "localhost", "run-tests", "--module",
                            "nirmaan_stack.api.hod.test_print_context"], f"{CONT_DEV}/frappe-bench", 8),
    ("test_zones", ["bench", "--site", "localhost", "run-tests", "--module", "nirmaan_stack.services.hod.test_zones"],
     f"{CONT_DEV}/frappe-bench", 20),
    ("hodZones.test.ts", ["npx", "vitest", "run", "src/pages/HandoverDocuments/hodZones.test.ts", "--maxWorkers=1"],
     f"{CONT_DEV}/frappe-bench/apps/nirmaan_stack/frontend", 30),
]
DOCS = [
    ("frontend/.claude/plans/handover-documents-plan.md", [
        "## Owner rulings 2026-12-04/05: zones, a zone's Location, bold names and dates",
        "differs from the project's address** (`hodZones.withTidyLocation`)",
        "and so are the Defects Liability Period's from and to dates",
        "`api/hod/test_print_context.py` fails when the fixture and the repo copy differ",
        "| 6 | Zones on six documents; a Location per zone"]),
    ("GLOSSARY.md", ["## Handover documents (HOD)", "- **Zone (of a handover document)**", "- **Location (of a zone)**"]),
]


def summary(text: str) -> str:
    """The run's own result lines: bench's unittest writes them on stderr, vitest on stdout with its config warnings
    after them, so neither "the last lines" works for both."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    k = next((i for i, ln in enumerate(lines) if re.match(r"\s*(Ran \d+ tests?|Test Files )", ln)), None)
    if k is None:
        return "\n".join(lines[-6:])
    return "\n".join(lines[max(0, k - 2): k + 4])


def evidence_page(name: str, title: str, blocks: list[tuple[str, str, str]]) -> Path:
    """A plain page of evidence blocks (id, heading, text), each <pre> addressable by its id for a pin."""
    body = "".join(f'<h2>{html_lib.escape(h)}</h2><pre id="{i}">{html_lib.escape(t)}</pre>' for i, h, t in blocks)
    f = out / "files" / f"{name}.html"
    f.parent.mkdir(exist_ok=True)
    f.write_text("<!doctype html><meta charset=utf-8><style>body{font:14px system-ui;margin:24px;max-width:1240px}"
                 "pre{background:#f6f8fa;border:1px solid #d0d7de;padding:10px;white-space:pre-wrap;font:12px ui-monospace,"
                 "monospace}h1{font-size:20px}h2{font-size:15px;margin:18px 0 6px}mark{background:#fff3b0}</style>"
                 f"<h1>{html_lib.escape(title)}</h1>{body}")
    return f


def c4_tests_docs() -> None:
    runs = []
    for label, cmd, cwd, want in TESTS:
        res = subprocess.run(["docker", "exec", "-w", cwd, CONTAINER, *cmd], capture_output=True, text=True, timeout=600)
        text = re.sub(r"\x1b\[[0-9;]*m", "", res.stdout + res.stderr)
        (out / "files" / f"c4-{label}.txt").parent.mkdir(exist_ok=True)
        (out / "files" / f"c4-{label}.txt").write_text(text)
        m = re.search(r"Ran (\d+) tests?.*?\n\s*\n?(OK|FAILED[^\n]*)", text, re.S)
        v = re.search(r"Tests\s+(\d+) passed(?: \((\d+)\))?", text)
        if m:
            n, ok = int(m.group(1)), m.group(2) == "OK"
        elif v:
            n, ok = int(v.group(1)), "failed" not in text.split("Tests", 1)[-1].split("\n", 1)[0]
        else:
            n, ok = 0, False
        w.check("c4", "tests", f"{label}: {want} tests run and pass", f"{n} run, {'OK' if ok else 'not OK'}; exit "
                f"{res.returncode}", ok and n == want and res.returncode == 0)
        tail = summary(text)
        runs.append((f"t{len(runs)}", f"{label}: docker exec -w {cwd} … {' '.join(cmd)}", tail))
    page_f = evidence_page("c4-tests", "c4 · the branch's tests, run in the frappe container (localhost)", runs)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p_:
        b_ = p_.chromium.launch()
        tab = b_.new_page(viewport={"width": 1280, "height": 860})
        tab.goto(page_f.resolve().as_uri())
        w.step(tab, "c4", "after", "Tests", "frappe container", "The three test runs, the last lines of each "
               "(full output under files/).", pins=[pin(tab.locator(f"#{i}"), f"{lbl.split(':')[0]}: passed.", "info")
                                                   for i, lbl, _ in runs])
        blocks = []
        for path, needles in DOCS:
            text = (ROOT / path).read_text()
            for k, nd in enumerate(needles):
                found = nd in text
                w.check("c4", "docs", f"{path} holds: {nd.replace(chr(10), ' ')[:90]}", "found" if found else "missing",
                        found)
            head = needles[0]
            at = text.find(head)
            excerpt = text[at: at + (2600 if path.endswith("plan.md") else 1200)] if at >= 0 else "(section missing)"
            blocks.append((f"d{len(blocks)}", path, excerpt))
        doc_f = evidence_page("c4-docs", "c4 · the docs on this branch (read from the checkout)", blocks)
        tab.goto(doc_f.resolve().as_uri())
        w.step(tab, "c4", "after", "Docs", "repo checkout", "The HOD plan's new section (start) and the glossary's new "
               "section.", pins=[pin(tab.locator("#d0"), "Owner rulings 2026-12-04/05.", "info")])
        tab.locator("#d1").scroll_into_view_if_needed()
        w.step(tab, "c4", "after", "Docs", "repo checkout", "GLOSSARY.md: Handover documents (HOD), Zone and Location.",
               pins=[pin(tab.locator("#d1"), "Zone (of a handover document); Location (of a zone).", "info")])
        b_.close()


def c3_rows_end() -> None:
    c3_rows(end=True)


# ---------------------------------------------------------------- run


def guarded(cid: str, fn) -> None:
    try:
        fn()
    except Exception as e:
        traceback.print_exc()
        w.check(cid, "walk", f"{fn.__name__} runs to its end", f"stopped: {type(e).__name__}: "
                f"{str(e).splitlines()[0][:200]}", False, kind="must")
        STOPPED.add(cid)


STOPPED: set = set()
PLAN = [("c3", c3_rows), ("c1", c1_after), ("c3", c23_single), ("c2", c2_boxes), ("c2", c2_zones), ("c2", c2_admin),
        ("c3", c3_rows_end), ("c4", c4_tests_docs)]
for cid, fn in PLAN:
    print(f"== {cid} {fn.__name__}", flush=True)
    guarded(cid, fn)

for c in w.data["changes"]:
    if c["status"] == "not_walked" and c["reason"]:
        continue
    if not any(x["change"] == c["id"] for x in w.data["steps"] + w.data["checks"]):
        continue
    bad = [k for k in w.data["checks"] if k["change"] == c["id"] and not k["ok"] and k["kind"] == "must"]
    musts = [p for s in w.data["steps"] if s["change"] == c["id"] for p in s["pins"] if p["kind"] == "must"]
    w.status(c["id"], "failed" if bad or musts else "seen",
             "; ".join(f"{k['role']}: expected {k['expect']}, saw {k['seen']}" for k in bad)[:600])
print(w.save())
