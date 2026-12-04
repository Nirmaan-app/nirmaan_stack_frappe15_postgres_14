"""Walk branch tds/stakeholders (Import TDS from Other Project; the TDS Stakeholders list, its seed and its manager tab)
on its env and on an env of develop, before vs after. The branch has no PR: its claims are its 7 commits
(9e4fe0d61..c80cbad52 on develop 64e696ddb), listed as c1-c17 in the task brief.

    python3 .claude/skills/pr-walk/bin/walk_branch_tds_stakeholders.py <out dir> --after <env> [--before <env>] \
        --admin <email> --pmo <email> --pm <email> --data-note <text> [--password <pw>] [--claims c2,c3,...] \
        [function ...]

`--before` is needed only by before_pm and before_admin. `--claims` records only those claims: a step of another
claim still clicks its control (so the walk moves on as before) but is not shot, and its checks are dropped. A
re-walk of some claims names the functions that reach them and passes `--claims`.

Run it from the checkout root with the three users' passwords set on both envs and both envs served. `--pm` is a
Project Manager with two projects that have a TDS setup and one that has none (`free_users.py` lists unlocked PMs).

Every record is picked by query at the start, from the env's own data: the Import dialog's verdicts are recomputed
with a port of `importVerdict` (`frontend/src/utils/tdsRequestRules.ts`) over `get_import_rows`, never read off the
screen. The walk writes on the after env only: one first TDS setup on the PM's project with no setup, the rows it
sends from the Import cart, and the companies it adds (made-up names with the run's time), which are the only
companies it edits or deletes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import subprocess
import sys
import time
import traceback
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[1] / "verify" / "bin"))
sys.path.insert(0, str(HERE))
from drive import session, sidebar  # noqa: E402
from record import Walk, pin  # noqa: E402

DEVENV = str(ROOT / "scripts/devenv/devenv.sh")

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("only", nargs="*")
ap.add_argument("--after", required=True)
ap.add_argument("--before", default="")
ap.add_argument("--claims", default="", help="record only these claim ids (comma-separated)")
ap.add_argument("--admin", required=True, help="an Admin (or Software Developer)")
ap.add_argument("--pmo", required=True, help="a PMO Executive")
ap.add_argument("--pm", required=True, help="a Project Manager (see the docstring)")
ap.add_argument("--password", default="WalkPw-Tds-2026")
ap.add_argument("--data-note", required=True)
a = ap.parse_args()
ENVS = {"after": a.after, "before": a.before or "(not walked)"}
SEL = {c.strip() for c in a.claims.split(",") if c.strip()}
out = Path(a.out)
RUN = time.strftime("%H%M%S")
# WALK_TRIAL=1: a trial run while the walk is written. It cancels the two setup dialogs instead of confirming them, so
# the PM's one project with no setup is still unset for the real run.
TRIAL = os.environ.get("WALK_TRIAL") == "1"



class PartWalk(Walk):
    """A Walk that records only the claims in SEL (all when SEL is empty). A step of another claim still clicks."""

    def step(self, page, cid, side, role, user, caption, click=None, pins=(), settle_ms=1200):
        if not SEL or cid in SEL:
            return super().step(page, cid, side, role, user, caption, click=click, pins=pins, settle_ms=settle_ms)
        page.wait_for_timeout(settle_ms)
        if click is not None:
            click.first.click()
            page.wait_for_load_state("networkidle")
        return {}

    def check(self, cid, role, expect, seen, ok, kind="must"):
        if not SEL or cid in SEL:
            return super().check(cid, role, expect, seen, ok, kind)
        return ok

    def status(self, cid, status, reason=""):
        if not SEL or cid in SEL:
            super().status(cid, status, reason)


w = PartWalk(out, pr={"number": "tds/stakeholders",
                  "title": "TDS: Import from Other Project, and the TDS Stakeholders list (seed, setup picks, manager)",
                  "url": "", "author": "", "head": "57bfca0e8", "base": "64e696ddb"},
         envs=ENVS, data_note=a.data_note)

C = [
    ("c1", "1 · Import button", "A project's TDS tab shows \"Import from Other Project\" beside \"Create New Request\", and "
     "inside the Create New Request form. Before: no such button."),
    ("c2", "2 · Source project list", "The dialog's \"Source project\" lists only projects that have a TDS setup (a Project "
     "TDS Setting), by project name, never the current project."),
    ("c3", "3 · Row verdicts", "A Repository pick is tickable; a row already on this project is greyed \"Already on this "
     "project\"; a Rejected-by-Client row here is greyed; a row whose TDS Item + Make left the Repository is greyed \"No "
     "longer in TDS Repository\"; a custom/New Make row whose file is missing is greyed \"Datasheet missing\". Old rows "
     "(ITEM-/CUS- ids) are not listed; the line under the list counts them. A New Make row whose TDS Item was deleted is "
     "greyed \"TDS Item no longer exists\" (fix 57bfca0e8; a Project Custom row is untouched), and a cart without it sends."),
    ("c4", "4 · Badges", "A Project Custom row shows the yellow \"PROJECT CUSTOM\" badge and a New Make row the blue \"NEW "
     "MAKE\" badge, in the dialog and again in the cart (a cart that holds both kinds)."),
    ("c5", "5 · Admin/PMO only", "For a role that is not Admin, Developer or PMO Executive, Project Custom and New Make rows "
     "are greyed \"Admin/PMO only\". As PMO they are tickable."),
    ("c6", "6 · Add to cart and Send", "Ticked rows go to the cart; every cart row's BOQ Ref is editable (multi-line, 500 "
     "characters max); Send creates Pending rows with a new Request ID. A custom row's datasheet is a new File attached "
     "to the new row, not the source row's File. The source project's rows are unchanged."),
    ("c7", "7 · Rejected row replaced", "An importable row whose item + make is Rejected (by Admin) on the target: the "
     "dialog's count line and the cart tag show it, and Send replaces it."),
    ("c8", "8 · Setup boxes pick from the list", "Each setup box's menu lists the companies having that box's role first, "
     "then \"Other companies\"; each company's full name on its own line with its Types as coloured tags; a company with "
     "two Types is listed first in both its boxes. Typing searches with the app's fuzzy search (words in any order). The "
     "menu scrolls with the mouse wheel. Typing a name not in the list does not crash the page; the \"+ Add '<typed>' as a new "
     "stakeholder\" row is drawn on its own, in blue (fix 57bfca0e8). Before: free-text name inputs and logo uploads."),
    ("c9", "9 · No typed names; adding", "A typed name that is not picked is refused on Confirm (\"Pick a company from the "
     "list, or add it\"). \"+ Add '<typed>' as a new stakeholder\" opens the add dialog with the box's Type picked; more "
     "Types can be added; saving picks the new company. A name already in the list (any capitals) is refused. The "
     "top-right \"Add TDS Stakeholder\" asks for Types."),
    ("c10", "10 · MEP Contractor on Nirmaan", "A new setup's MEP Contractor box starts on Nirmaan with its logo."),
    ("c11", "11 · Logo copy", "Confirming a setup copies each picked company's logo into a new File of the project's setup. "
     "Replacing one box's logo in an edit changes only that project's logo, never the company's. A switched-off box with "
     "a picked company keeps its logo field unchanged on save."),
    ("c12", "12 · Old project unchanged", "A project set up before the list (a saved typed name) opens in edit with that "
     "name accepted until the box is edited: Confirm works without picking."),
    ("c13", "13 · Manager tab", "TDS Repository › \"TDS Stakeholders\" tab: every company; the Types column shows every "
     "Type as coloured tags; the Type filter takes several Types (companies having any; a Type picked quickly after "
     "another is not lost, fix 57bfca0e8); the Customer facet; \"Only "
     "companies with no logo\"; search by Name and by ID; Export. Admin/Developer have Edit and Delete; PMO has "
     "neither but can add. Before: no such tab."),
    ("c14", "14 · Edit dialog", "Editing a company with two Types shows both. The Logo field shows the logo large with "
     "Replace and Remove; Remove shows \"Logo removed\" and Undo; Replace shows the new logo and \"Not saved yet\"; Save "
     "stores it. Name and Type changes save. A project already set up with the company keeps its old name and logo."),
    ("c15", "15 · Delete", "Deleting a company (one this walk made) asks first, removes it from the list, and a project "
     "that picked it keeps its name and logo copy."),
    ("c16", "16 · Seed results (no screen)", "The seed patch fills the list from every project's TDS setup: companies with "
     "every role as a Type, Nirmaan with a logo, nothing named only on the test project, every company with a Type."),
    ("c17", "17 · Phone and tablet", "At 390 px and 820 px: the manager tab, the edit dialog (Save visible, scrolls "
     "inside), the TDS setup dialog (title above \"Add TDS Stakeholder\" at 390; boxes one column at 390, two at 820) and "
     "the Import dialog (filters stacked at 390; its table scrolls sideways); the TDS Repository tab strip shows all four "
     "tabs, scrolling sideways on a phone (fix 57bfca0e8). The page never scrolls sideways."),
    ("c18", "Not walked: list load failure; docs commit", "\"Couldn't load the company list\" needs the list call to fail; "
     "commit 14d158c9b is docs only."),
]
for cid, title, claim in C:
    if not SEL or cid in SEL:
        w.change(cid, title, claim)
w.status("c18", "not_walked", "the \"Couldn't load the company list\" message needs the list call to fail (covered by "
         "vitest companyMenuMessage); commit 14d158c9b (glossary, domain doc, ADR-0056) changes no screen")

# ---------------------------------------------------------------- DB

VERDICTS = r'''
import json, sys
import frappe
from collections import Counter
from nirmaan_stack.api.tds.import_rows import get_import_rows

# A port of importVerdict (frontend/src/utils/tdsRequestRules.ts at 57bfca0e8): legacy, itemGone, notInRepository,
# datasheetMissing, adminOnly, inCart, onProject / clientRejected, then importable (with the Rejected row it replaces).
def legacy(r):
    i = r.get("tds_item_id") or ""
    return not i.startswith("PCUS-") and (not i or i.startswith(("ITEM-", "CUS-")))

def kind_of(r):
    if (r.get("tds_item_id") or "").startswith("PCUS-"): return "custom"
    if r.get("in_repository"): return "pick"
    if r.get("tds_status") == "New" or r.get("own_datasheet"): return "newMake"
    return None

def fold(s): return (s or "").strip().lower()

def same(row, cand):
    if cand["custom"]:
        return ((row.get("tds_item_id") or "").startswith("PCUS-")
                and (fold(row.get("tds_item_name")), (row.get("tds_make") or "").strip())
                == (fold(cand["name"]), (cand["make"] or "").strip()))
    return row.get("tds_item_id") == cand["id"] and row.get("tds_make") == cand["make"]

def verdict(r, can_new, trows):
    if legacy(r): return None, "legacy", None
    # A non-custom row whose TDS Item was deleted: get_import_rows sends item_name None for it.
    if not (r.get("tds_item_id") or "").startswith("PCUS-") and r.get("item_name") is None: return None, "itemGone", None
    k = kind_of(r)
    if not k: return None, "notInRepository", None
    if k != "pick" and not r.get("own_datasheet"): return k, "datasheetMissing", None
    if k != "pick" and not can_new: return k, "adminOnly", None
    cand = {"custom": k == "custom", "id": "" if k == "custom" else r.get("tds_item_id"),
            "name": r.get("tds_item_name"), "make": r.get("tds_make")}
    live = next((t for t in trows if t.get("tds_status") != "Rejected" and same(t, cand)), None)
    if live: return k, ("clientRejected" if live.get("client_status") == "Rejected by Client" else "onProject"), None
    rep = next((t for t in trows if t.get("tds_status") == "Rejected" and same(t, cand)), None)
    return k, None, rep and rep.get("name")

def target_rows(project):
    return frappe.get_all("Project TDS Item List", filters={"tdsi_project_id": project},
                          fields=["name", "tds_item_id", "tds_item_name", "tds_make", "tds_status", "client_status"],
                          limit_page_length=0)

def as_user(user, fn, *args):
    frappe.set_user(user)
    try:
        return fn(*args)
    finally:
        frappe.set_user("Administrator")

def rows_seen(user, source, target, can_new):
    trows = target_rows(target)
    res = []
    for r in as_user(user, get_import_rows, source):
        k, b, rep = verdict(r, can_new, trows)
        res.append({"name": r.name, "item": r.tds_item_name, "make": r.tds_make, "kind": k, "block": b,
                    "replaces": rep, "attachment": r.tds_attachment, "item_exists": bool(r.item_name),
                    "new_make_like": r.get("tds_status") == "New" or bool(r.get("own_datasheet"))})
    return res

def project_name(p):
    return frappe.db.get_value("Projects", p, "project_name")
'''

FACTS = VERDICTS + r'''
a = json.loads(sys.argv[1])
admin, pmo, pm = a["admin"], a["pmo"], a["pm"]
f = {}
settings = frappe.get_all("Project TDS Setting", pluck="name")
frappe.set_user(pm)
pm_projects = frappe.get_list("Projects", pluck="name", limit_page_length=0, order_by="creation desc")
pm_settings = frappe.get_list("Project TDS Setting", pluck="name", limit_page_length=0)
frappe.set_user(pmo)
pmo_settings = frappe.get_list("Project TDS Setting", pluck="name", limit_page_length=0)
frappe.set_user("Administrator")
f["pm_settings"] = pm_settings
f["pmo_settings_n"] = len(pmo_settings)

# c5 pair: a PM target with a setup, and another PM-readable setup holding a custom / New Make row the PM sees greyed.
c5 = None
for t in [p for p in pm_projects if p in pm_settings]:
    for s in [x for x in pm_settings if x != t]:
        seen = rows_seen(pm, s, t, False)
        if any(r["block"] == "adminOnly" for r in seen):
            c5 = {"target": t, "source": s, "pm_rows": seen, "pmo_rows": rows_seen(pmo, s, t, True)}
            break
    if c5: break
f["c5"] = c5

# c3 pair: the target + source (PMO's view) covering the most greyed cases.
cache = {s: as_user(pmo, get_import_rows, s) for s in settings}
best = None
for t in settings:
    trows = target_rows(t)
    for s in settings:
        if s == t: continue
        c = Counter(verdict(r, True, trows)[1] for r in cache[s])
        score = (sum(1 for k in ("onProject", "clientRejected", "notInRepository", "itemGone", "datasheetMissing", "legacy", None) if c[k]),
                 sum(1 for r in cache[s] if kind_of(r) == "newMake" and not legacy(r)), c["clientRejected"])
        if best is None or score > best[0]:
            best = (score, t, s)
f["c3"] = {"target": best[1], "source": best[2], "rows": rows_seen(pmo, best[2], best[1], True)}
f["c3"]["pm_can_read"] = best[1] in pm_settings
missing_any = sum(1 for s in settings for r in cache[s] if verdict(r, True, [])[1] == "datasheetMissing")
f["datasheet_missing_anywhere"] = missing_any

# c6: into the c5 target as PMO: a pick + a Project Custom row from one source, a New Make row from another.
t6 = c5["target"] if c5 else best[1]
picks = None
for s in settings:
    if s == t6: continue
    seen = rows_seen(pmo, s, t6, True)
    p = next((r for r in seen if r["kind"] == "pick" and not r["block"]), None)
    cu = next((r for r in seen if r["kind"] == "custom" and not r["block"]), None)
    if p and cu:
        picks = {"source": s, "pick": p, "custom": cu}
        break
# A New Make row whose TDS Item still exists (sent), and a row whose TDS Item is gone (greyed "TDS Item no longer
# exists" since 57bfca0e8): a New Make one (its own datasheet) first, from the source holding the most of them.
nm, gone = None, None
for s in settings:
    if s == t6: continue
    seen = rows_seen(pmo, s, t6, True)
    if not nm:
        r = next((r for r in seen if r["kind"] == "newMake" and not r["block"] and r["item_exists"]), None)
        nm = r and {"source": s, "row": r}
    g = [r for r in seen if r["block"] == "itemGone"]
    rank = (sum(r["new_make_like"] for r in g), len(g))
    if g and (not gone or rank > gone["rank"]):
        gone = {"source": s, "row": next((r for r in g if r["new_make_like"]), g[0]), "n": len(g), "rank": rank}
f["c6"] = {"target": t6, "picks": picks, "newmake": nm, "gone": gone}
f["gone_rows_anywhere"] = sum(1 for s in settings for r in cache[s] if verdict(r, True, [])[1] == "itemGone")
f["newmake_live_anywhere"] = sum(1 for s in settings for r in cache[s] if not legacy(r) and kind_of(r) == "newMake"
                                 and verdict(r, True, [])[1] != "itemGone")
f["not_in_repo_anywhere"] = sum(1 for s in settings for r in cache[s] if verdict(r, True, [])[1] == "notInRepository")
f["gone_newmake_anywhere"] = sum(1 for s in settings for r in cache[s] if verdict(r, True, [])[1] == "itemGone"
                                 and (r.get("tds_status") == "New" or r.get("own_datasheet")))
# c7: any importable row that would replace a Rejected row on the c6 target.
f["c7"] = next(({"source": s, "row": r} for s in settings if s != t6 for r in rows_seen(pmo, s, t6, True)
                if r["replaces"] and not r["block"]), None)

# First setup: the PM's newest project with no setup.
f["unset"] = next((p for p in pm_projects if p not in settings), None)

# c12: an old setup (pre-list) whose every enabled box has a name, not any project the walk uses.
used = {f["c3"]["target"], f["c3"]["source"], t6} | ({c5["source"]} if c5 else set())
BOXF = [("client_name", "enable_client"), ("manager_name", "enable_manager"), ("architect_name", "enable_architect"),
        ("data_tjxu", "enable_consultant"), ("gc_contractor_name", "enable_gc_contractor"),
        ("mep_contractor_name", "enable_mep_contractor")]
old = None
for s in frappe.get_all("Project TDS Setting", fields=["*"], order_by="creation desc"):
    if s.name in used: continue
    if all((s.get(n) or "").strip() for n, e in BOXF if str(s.get(e)) in ("1", "True")):
        old = dict(s); break
f["c12"] = {k: (str(v) if v is not None else None) for k, v in old.items()} if old else None

# Stakeholders.
stk = frappe.get_all("TDS Stakeholders", fields=["name", "stakeholder_name", "stakeholder_type", "logo", "customer"],
                     order_by="stakeholder_name asc")
types = {}
for t in frappe.get_all("TDS Stakeholder Type", filters={"parenttype": "TDS Stakeholders"}, fields=["parent", "stakeholder_type"]):
    types.setdefault(t.parent, []).append(t.stakeholder_type)
ORDER = ["Client", "Project Manager", "Architect", "Consultant", "GC Contractor", "MEP Contractor"]
for s in stk:
    s["types"] = [t for t in ORDER if t in set(types.get(s.name, []))]
f["stk"] = stk
f["n_stk"] = len(stk)
two = [s for s in stk if len(s["types"]) == 2]
f["two"] = two[0] if two else None
f["n_two_plus"] = sum(1 for s in stk if len(s["types"]) >= 2)
f["n_no_types"] = sum(1 for s in stk if not s["types"])
f["no_logo"] = sum(1 for s in stk if not s["logo"])
f["with_customer"] = sum(1 for s in stk if s["customer"])
nir = [s for s in stk if fold(s["stakeholder_name"]) == "nirmaan"]
f["nirmaan"] = nir[0] if nir else None
f["patch"] = bool(frappe.db.sql("select 1 from \"tabPatch Log\" where patch like %s", ("%seed_tds_stakeholders%",)))
# Names on the test project and on no other project.
NAMEF = [n for n, e in BOXF]
def names_of(rows): return {fold(r.get(n)) for r in rows for n in NAMEF if (r.get(n) or "").strip() and fold(r.get(n)) != "na"}
test = names_of(frappe.get_all("Project TDS Setting", filters={"name": "TestCity-PROJ-00001"}, fields=NAMEF))
rest = names_of(frappe.get_all("Project TDS Setting", filters={"name": ["!=", "TestCity-PROJ-00001"]}, fields=NAMEF))
only_test = test - rest
f["only_test_names"] = sorted(only_test)
f["only_test_in_list"] = sorted(s["stakeholder_name"] for s in stk if fold(" ".join((s["stakeholder_name"] or "").split())) in only_test)
f["names"] = {p: project_name(p) for p in {f["c3"]["target"], f["c3"]["source"], t6, f["unset"],
                                           *( [c5["source"]] if c5 else []), *([picks["source"]] if picks else []),
                                           *([nm["source"]] if nm else []), *([old["name"]] if old else [])} if p}
# Users see the walk's records.
frappe.set_user(pm)
f["pm_sees"] = {p: len(frappe.get_list("Project TDS Item List", filters={"tdsi_project_id": p}, pluck="name", limit_page_length=0))
                for p in ([c5["target"], c5["source"]] if c5 else [])}
frappe.set_user(pmo)
f["pmo_sees"] = {p: len(frappe.get_list("Project TDS Item List", filters={"tdsi_project_id": p}, pluck="name", limit_page_length=0))
                 for p in {f["c3"]["target"], f["c3"]["source"], t6}}
f["pmo_sees_stk"] = len(frappe.get_list("TDS Stakeholders", pluck="name", limit_page_length=0))
frappe.set_user("Administrator")
f["started"] = str(frappe.utils.now_datetime())
print("JSON " + json.dumps(f, default=str))
'''

FACTS_BEFORE = r'''
import json, sys
import frappe
a = json.loads(sys.argv[1])
f = {"stk_doctype": bool(frappe.db.exists("DocType", "TDS Stakeholders"))}
print("JSON " + json.dumps(f))
'''

SETTING_STATE = r'''
import json, sys
import frappe
project = sys.argv[1]
names = json.loads(sys.argv[2]) if len(sys.argv) > 2 else []
s = frappe.db.get_value("Project TDS Setting", {"tds_project_id": project}, "*", as_dict=True)
LOGOS = ["client_logo", "mananger_logo", "architect_logo", "consultant_logo", "gc_contractor_logo", "mep_contractorlogo"]
res = {"setting": None, "files": {}, "stk": {}}
if s:
    res["setting"] = {k: (str(v) if v is not None else None) for k, v in s.items()}
    for lf in LOGOS:
        url = s.get(lf)
        if url:
            res["files"][lf] = frappe.get_all("File", filters={"file_url": url, "attached_to_doctype": "Project TDS Setting",
                                                                "attached_to_name": s.name}, fields=["name", "file_url", "attached_to_field"])
for n in names:
    st = frappe.db.get_value("TDS Stakeholders", n, ["name", "stakeholder_name", "logo"], as_dict=True) \
        or frappe.db.get_value("TDS Stakeholders", {"stakeholder_name": n}, ["name", "stakeholder_name", "logo"], as_dict=True)
    if st:
        st = dict(st)
        st["types"] = frappe.get_all("TDS Stakeholder Type", filters={"parent": st["name"], "parenttype": "TDS Stakeholders"},
                                     pluck="stakeholder_type", order_by="idx asc")
        st["files"] = frappe.get_all("File", filters={"attached_to_doctype": "TDS Stakeholders", "attached_to_name": st["name"]},
                                     fields=["name", "file_url"])
    res["stk"][n] = st
print("JSON " + json.dumps(res, default=str))
'''

SENT_ROWS = r'''
import json, sys
import frappe
target, since = sys.argv[1], sys.argv[2]
src = json.loads(sys.argv[3])
rows = frappe.get_all("Project TDS Item List", filters={"tdsi_project_id": target, "creation": [">", since]},
                      fields=["name", "tds_item_id", "tds_item_name", "tds_make", "tds_status", "tds_request_id",
                              "tds_attachment", "tds_boq_line_item", "creation"], order_by="creation asc")
for r in rows:
    r["files"] = frappe.get_all("File", filters={"attached_to_doctype": "Project TDS Item List", "attached_to_name": r.name},
                                fields=["name", "file_url"])
sources = {}
for n in src:
    sources[n] = {"row": frappe.db.get_value("Project TDS Item List", n, ["modified", "tds_attachment", "tds_status"], as_dict=True),
                  "files": frappe.get_all("File", filters={"attached_to_doctype": "Project TDS Item List", "attached_to_name": n},
                                          fields=["name", "file_url"])}
print("JSON " + json.dumps({"rows": rows, "sources": sources}, default=str))
'''

# The Source project list as the DB gives it now, for a user and a target: every Project TDS Setting the user can read
# but the target's, by project name. Read at the moment the menu is read, so a setup made earlier in the walk counts.
SOURCES_NOW = r'''
import json, sys
import frappe
user, target = sys.argv[1], sys.argv[2]
frappe.set_user(user)
rows = frappe.get_list("Project TDS Setting", fields=["name", "tds_project_name"], limit_page_length=0)
frappe.set_user("Administrator")
# Stripped as the menu's text is (a project name may end in a space).
names = sorted((r.tds_project_name or r.name).strip() for r in rows if r.name != target)
print("JSON " + json.dumps({"n_all": len(rows), "names": names}))
'''

# Companies in TDS Stakeholders having any of the given Types, now.
TYPE_COUNT = r'''
import json, sys
import frappe
types = json.loads(sys.argv[1])
n = len(set(frappe.get_all("TDS Stakeholder Type", filters={"parenttype": "TDS Stakeholders", "stakeholder_type": ["in", types]},
                           pluck="parent", limit_page_length=0)) & set(frappe.get_all("TDS Stakeholders", pluck="name", limit_page_length=0)))
print("JSON " + json.dumps(n))
'''


def sources_now(tag: str, user: str, target: str) -> dict:
    return db_json(a.after, f"sources_now_{tag}", SOURCES_NOW, user, target)


def db_json(task: str, name: str, code: str, *args: str) -> dict:
    src = out / "db" / f"{name}.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(code)
    res = subprocess.run([DEVENV, "script", task, str(src), *args], capture_output=True, text=True, timeout=900)
    (out / "db" / f"{name}.txt").write_text(res.stdout + res.stderr)
    line = next((ln for ln in res.stdout.splitlines() if ln.startswith("JSON ")), None)
    if line is None:
        raise RuntimeError(f"{name} on {task} printed no JSON:\n{res.stdout[-800:]}\n{res.stderr[-1500:]}")
    return json.loads(line[5:])


ARGS = json.dumps({"admin": a.admin, "pmo": a.pmo, "pm": a.pm})
F = db_json(a.after, "facts_after", FACTS, ARGS)
FB = db_json(a.before, "facts_before", FACTS_BEFORE, ARGS) if a.before else {}
if not a.before and {"before_pm", "before_admin"} & set(a.only or ["before_pm"]):
    sys.exit("walk: before_pm and before_admin need --before")
N = F["names"]
C5, C3, C6 = F["c5"], F["c3"], F["c6"]
if not C5:
    sys.exit("walk: no PM pair (target + source with an Admin/PMO-only row) for --pm")
UNSET = F["unset"]
TWO = F["two"]
NIR = F["nirmaan"]
STATE: dict = {}

# ---------------------------------------------------------------- helpers


def png(path: Path, rgb: bytes) -> Path:
    """A 64x32 solid-colour PNG: a made-up logo drawn at run time."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + rgb * 64 for _ in range(32))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 32, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


def settle(page, ms: int = 1000) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def sidebar_projects(page) -> None:
    if page.locator('[data-sidebar="menu-button"]').get_by_text("Projects", exact=True).count():
        sidebar(page, "Projects")
    else:
        sub = page.locator('[data-sidebar="menu-sub-button"]').get_by_text("Projects", exact=True)
        if not sub.is_visible():
            sidebar(page, "Admin Options")
        sub.click()
        page.wait_for_load_state("networkidle")


def open_tds(page, project: str, cid: str | None = None, side: str = "", role: str = "", user: str = "") -> None:
    """Sidebar -> Projects -> the project -> its TDS tab (recorded as steps when cid is given)."""
    sidebar_projects(page)
    name = N.get(project) or project
    page.get_by_placeholder(re.compile("search", re.I)).first.fill(name)
    link = page.get_by_role("link", name=name, exact=True).first
    link.wait_for(timeout=30_000)
    if cid:
        w.step(page, cid, side, role, user, f"Sidebar › Projects, search \"{name}\". Open it.", click=link)
    else:
        link.click()
    page.wait_for_url(re.compile(r"/projects/"))
    page.get_by_text("Loading data...").wait_for(state="hidden", timeout=60_000)
    tab = page.get_by_role("button", name="TDS", exact=True)
    if cid:
        w.step(page, cid, side, role, user, f"{name}: open the TDS tab.", click=tab)
    else:
        tab.click()
    settle(page, 1500)


def choose(page, combobox, text: str, start: bool = True) -> None:
    combobox.click()
    combobox.fill(text)
    rx = ("^" if start else "") + re.escape(text)
    page.get_by_role("option", name=re.compile(rx)).first.click()


def no_hscroll(page) -> tuple[int, int]:
    return page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")


def menu_groups(page) -> list[dict]:
    """The open react-select menu: each group's heading and its options' first lines."""
    return page.evaluate("""() => {
        const lb = [...document.querySelectorAll('[id$="-listbox"]')].pop();
        if (!lb) return [];
        return [...lb.children].map(g => {
            const opts = [...g.querySelectorAll('[role=option]')].map(o => o.innerText.split('\\n')[0].trim());
            const head = g.firstElementChild && !g.firstElementChild.matches('[role=option]') ? g.firstElementChild.innerText.trim() : '';
            return {heading: head, options: opts};
        });
    }""")


def option_tags(page, name: str) -> list[dict]:
    """The Type tags under an option, with their class (colour)."""
    return page.evaluate("""(name) => {
        const o = [...document.querySelectorAll('[role=option]')].find(x => x.innerText.split('\\n')[0].trim() === name);
        if (!o) return [];
        return [...o.querySelectorAll('span span span, span > span > span')].filter(s => !s.children.length)
            .map(s => ({text: s.innerText.trim(), cls: s.className}));
    }""", name)


def import_rows(dlg) -> list[dict]:
    return dlg.evaluate("""(d) => [...d.querySelectorAll('[data-testid=tds-import-row]')].map(r => ({
        block: r.dataset.blocked, text: r.innerText,
        item: r.querySelector('td:nth-child(2) .font-medium')?.childNodes[0]?.textContent?.trim(),
        badge: r.querySelector('[data-testid=tds-request-type-badge]')?.innerText || '',
        disabled: !!r.querySelector('button[role=checkbox]')?.disabled}))""")


def row_of(dlg, item: str, make: str):
    return dlg.get_by_test_id("tds-import-row").filter(has=dlg.page.get_by_role("checkbox", name=f"Tick {item} ({make})"))


def open_import(page, from_form: bool = False):
    # The visible one: the tab's while the history shows, the form's while the form shows.
    page.get_by_role("button", name="Import from Other Project").first.click()
    dlg = page.get_by_test_id("tds-import-dialog")
    dlg.wait_for()
    return dlg


def pick_source(page, dlg, project: str) -> None:
    choose(page, dlg.get_by_role("combobox", name="Source project"), N.get(project) or project)
    dlg.get_by_test_id("tds-import-row").or_(dlg.get_by_test_id("tds-import-empty")).first.wait_for(timeout=60_000)
    page.wait_for_timeout(800)


def open_repo_tab(page, cid: str | None = None, side: str = "", role: str = "", user: str = "") -> bool:
    sidebar(page, "TDS Repository")
    settle(page, 1500)
    tab = page.get_by_role("button", name="TDS Stakeholders", exact=True)
    if not tab.count():
        return False
    if cid:
        w.step(page, cid, side, role, user, "Sidebar › TDS Repository. Open the new \"TDS Stakeholders\" tab.", click=tab)
    else:
        tab.click()
    page.get_by_test_id("tds-stakeholders-manager").wait_for()
    settle(page, 2000)
    return True


def table_total(page) -> int:
    """The table's row count once it has settled: the same reading three times, 0.7 s apart (a filter refetches)."""
    def read() -> int:
        txt = page.get_by_test_id("tds-stakeholders-manager").inner_text()
        m = re.search(r"of (\d+)\)", txt)
        if m:
            return int(m.group(1))
        if re.search(r"No results", txt, re.I):
            return 0
        return page.get_by_test_id("tds-stakeholders-manager").locator("tbody tr").count()
    page.wait_for_load_state("networkidle")
    seen = [read()]
    for _ in range(20):
        page.wait_for_timeout(700)
        seen.append(read())
        if len(seen) >= 3 and seen[-1] == seen[-2] == seen[-3]:
            break
    return seen[-1]


def setup_dialog(page):
    d = page.get_by_role("dialog").filter(has_text="Set up TDS Repository").first
    d.wait_for()
    return d


def box_card(page, label: str):
    return page.get_by_test_id(f"tds-setup-box-{label}").locator("xpath=..")


def type_in_box(page, cb, text: str, side: str, role: str, user: str, cid: str, caption: str) -> bool:
    """Type `text` in a setup box. When the page crashes (the app's error screen), pin it once, reload, reopen the
    setup dialog and return False."""
    cb.click()
    cb.fill(text)
    page.wait_for_timeout(900)
    oops = page.get_by_text("Oops! Something went wrong.")
    if not oops.count():
        return True
    if not STATE.get("crash_pinned"):
        page.get_by_text("Show error details").click()
        page.wait_for_timeout(300)
        detail = page.get_by_text("Cannot read properties", exact=False)
        w.step(page, cid, side, role, user, f"{caption}: the whole page crashes.",
               pins=[pin(oops, "Typing in a setup box crashes the page (any name not in the list: the \"+ Add\" option "
                     "has no Types, and RoleCard's formatOptionLabel reads opt.types.length).", "must"),
                     pin(detail.first if detail.count() else oops, "The error the page shows.", "must")])
        STATE["crash_pinned"] = caption
    page.reload()
    page.wait_for_load_state("networkidle")
    page.get_by_text("Loading data...").wait_for(state="hidden", timeout=60_000)
    if not page.get_by_role("button", name=re.compile("Configure TDS Repository|Edit Details")).count():
        page.get_by_role("button", name="TDS", exact=True).click()
        settle(page, 1500)
    page.get_by_role("button", name=re.compile("Configure TDS Repository|Edit Details")).first.click()
    setup_dialog(page)
    settle(page, 1200)
    return False


def blur(page, title: str) -> None:
    """Close an open menu by clicking the dialog's title: Escape would close the Radix dialog itself."""
    page.get_by_role("heading", name=title, exact=True).last.click()
    page.wait_for_timeout(300)


def name_key(s: str) -> str:
    return " ".join((s or "").split()).lower()


# ---------------------------------------------------------------- before


def before_pm() -> None:
    side, role, user = "before", "Project Manager", a.pm
    with session(a.before, user, a.password) as (page, _):
        open_tds(page, C5["target"], "c1", side, role, user)
        n = page.get_by_role("button", name="Import from Other Project").count()
        w.check("c1", role, "before: no \"Import from Other Project\" on the TDS tab", f"{n} such button(s)", n == 0)
        create = page.get_by_role("button", name="Create New Request")
        w.step(page, "c1", side, role, user, "Before: the TDS tab has only \"Create New Request\". Open it.", click=create)
        settle(page, 1200)
        n = page.get_by_role("button", name="Import from Other Project").count()
        w.check("c1", role, "before: no import button inside the request form", f"{n}", n == 0)
        w.step(page, "c1", side, role, user, "Before: the request form has Reset but no import.",
               pins=[pin(page.get_by_role("button", name="Reset"), "No \"Import from Other Project\" beside Reset.", "info")])
        open_tds(page, UNSET)
        cfg = page.get_by_role("button", name="Configure TDS Repository")
        w.step(page, "c8", side, role, user, f"Before: {N.get(UNSET)} has no TDS setup. Configure it.", click=cfg)
        dlg = setup_dialog(page)
        settle(page, 1000)
        boxes = page.get_by_role("combobox", name="Client company").count()
        w.check("c8", role, "before: the setup boxes are typed names (no company picker)",
                f"{boxes} company picker(s); {dlg.get_by_role('textbox').count()} text box(es)", boxes == 0)
        w.step(page, "c8", side, role, user, "Before: each box is a free-text name and a logo upload.",
               pins=[pin(dlg.get_by_role("textbox").first, "Free text: any name is saved as typed.", "info")])
        mep = dlg.get_by_role("textbox").nth(5)
        w.step(page, "c10", side, role, user, "Before: the new setup's MEP Contractor box.",
               pins=[pin(mep, f"Before, MEP Contractor starts as: \"{mep.input_value()}\".", "info")])
        dlg.get_by_role("button", name="Cancel").click()


def before_admin() -> None:
    side, role, user = "before", "Admin", a.admin
    with session(a.before, user, a.password) as (page, _):
        sidebar(page, "TDS Repository")
        settle(page, 1500)
        n = page.get_by_role("button", name="TDS Stakeholders", exact=True).count()
        w.check("c13", role, "before: no TDS Stakeholders tab", f"{n} tab(s)", n == 0)
        w.step(page, "c13", side, role, user, "Before: TDS Repository has three tabs.",
               pins=[pin(page.get_by_role("button", name="Items SKUs", exact=True), "The last tab: no TDS Stakeholders.", "info")])
        w.check("c16", "DB", "before: no TDS Stakeholders doctype", str(FB["stk_doctype"]), not FB["stk_doctype"], "info")


# ---------------------------------------------------------------- after: Project Manager


def after_pm() -> None:
    side, role, user = "after", "Project Manager", a.pm
    with session(a.after, user, a.password) as (page, _):
        open_tds(page, C5["target"], "c1", side, role, user)
        imp = page.get_by_role("button", name="Import from Other Project")
        w.check("c1", role, "\"Import from Other Project\" beside \"Create New Request\"", f"{imp.count()} button(s)",
                imp.count() == 1 and page.get_by_role("button", name="Create New Request").count() == 1)
        w.step(page, "c1", side, role, user, "The TDS tab: \"Import from Other Project\" beside \"Create New Request\". Open "
               "Create New Request.", click=page.get_by_role("button", name="Create New Request"),
               pins=[pin(imp, "New: Import from Other Project.", "info")])
        settle(page, 1000)
        # Role locators skip hidden elements: with the form open only its own import button is found.
        inner = page.get_by_role("button", name="Import from Other Project").first
        w.step(page, "c1", side, role, user, "Inside the form: an import button beside Reset. Click it.", click=inner)
        dlg = page.get_by_test_id("tds-import-dialog")
        dlg.wait_for()
        cb = dlg.get_by_role("combobox", name="Source project")
        cb.click()
        page.wait_for_timeout(800)
        opts = [o.strip() for o in page.get_by_role("option").all_inner_texts()]
        want = sources_now("pm", user, C5["target"])["names"]
        w.check("c2", role, f"source list = the PM's projects with a TDS setup but this one, DB now: {want}", str(opts),
                sorted(opts) == want)
        w.check("c2", role, f"the current project ({N.get(C5['target'])}) is not offered", str(N.get(C5["target"]) in opts),
                N.get(C5["target"]) not in opts)
        w.step(page, "c2", side, role, user, f"The Source project menu, as a PM: {len(opts)} project(s).",
               pins=[pin(page.get_by_role("option").first, "Only projects with a TDS setup the PM can read.", "info")])
        page.get_by_role("option").filter(has_text=N[C5["source"]]).first.click()
        dlg.get_by_test_id("tds-import-row").or_(dlg.get_by_test_id("tds-import-empty")).first.wait_for(timeout=60_000)
        page.wait_for_timeout(800)
        rows = import_rows(dlg)
        exp_ao = [r for r in C5["pm_rows"] if r["block"] == "adminOnly"]
        seen_ao = [r for r in rows if r["block"] == "adminOnly"]
        w.check("c5", role, f"{len(exp_ao)} Admin/PMO-only row(s) greyed, ticks disabled",
                f"{len(seen_ao)} greyed, disabled {[r['disabled'] for r in seen_ao]}",
                len(seen_ao) == len(exp_ao) and all(r["disabled"] for r in seen_ao))
        w.check("c5", role, "each says \"Admin/PMO only\"", str([("Admin/PMO only" in r["text"]) for r in seen_ao]),
                all("Admin/PMO only" in r["text"] for r in seen_ao))
        legacy = sum(1 for r in C5["pm_rows"] if r["block"] == "legacy")
        line = dlg.get_by_test_id("tds-import-legacy-count")
        txt = line.inner_text() if line.count() else ""
        w.check("c3", role, f"{legacy} old rows not listed, counted under the list", f"listed {len(rows)}; line: {txt!r}",
                txt.startswith(f"{legacy} row") and len(rows) == len(C5["pm_rows"]) - legacy)
        r0 = exp_ao[0]
        w.step(page, "c5", side, role, user, f"As a PM, {N[C5['source']]}'s {r0['kind']} row is greyed \"Admin/PMO only\"; "
               f"{legacy} old rows are only counted.",
               pins=[pin(row_of(dlg, r0["item"], r0["make"]), "Admin/PMO only: tick disabled.", "info"),
                     pin(line, f"{legacy} old rows: counted, not listed (DB: {legacy}).", "info")])
        badge = row_of(dlg, r0["item"], r0["make"]).get_by_test_id("tds-request-type-badge")
        bt = badge.inner_text() if badge.count() else ""
        w.check("c4", role, "Project Custom row carries the PROJECT CUSTOM badge in the dialog" if r0["kind"] == "custom"
                else "New Make row carries the NEW MAKE badge", bt, bt.upper() in ("PROJECT CUSTOM", "NEW MAKE"))
        dlg.get_by_role("button", name="Cancel").click()
        dlg.wait_for(state="hidden")
        first_setup(page, side, role, user)


def first_setup(page, side: str, role: str, user: str) -> None:
    """c8 (menus), c9, c10, c11 on the PM's project with no setup; Confirm."""
    if not UNSET:
        for c in ("c9", "c10"):
            w.status(c, "not_walked", f"{a.pm} has no project without a TDS setup")
        return
    page.get_by_role("button", name="Back to TDS History").click()
    open_tds(page, UNSET)
    cfg = page.get_by_role("button", name="Configure TDS Repository")
    w.step(page, "c10", side, role, user, f"{N.get(UNSET)} has no TDS setup yet. Configure TDS Repository.", click=cfg)
    dlg = setup_dialog(page)
    settle(page, 1500)
    mep = page.get_by_test_id("tds-setup-box-MEP Contractor")
    logo_link = box_card(page, "MEP Contractor").locator("a[href]").first
    href = logo_link.get_attribute("href") if logo_link.count() else None
    # Loaded as an image, as the box would show it (fetch() can't follow a bucket redirect across origins).
    status = page.evaluate("""u => new Promise(res => { const i = new Image(); i.onload = () => res(i.naturalWidth > 0 ? 200 : 0);
        i.onerror = () => res(0); i.src = u; })""", href) if href else None
    w.check("c10", role, "MEP Contractor starts on Nirmaan", mep.inner_text(), "Nirmaan" in mep.inner_text())
    w.check("c10", role, f"with Nirmaan's logo ({(NIR or {}).get('logo')})", f"{href} (HTTP {status})",
            bool(NIR) and href == NIR["logo"] and status == 200)
    w.step(page, "c10", side, role, user, "A new setup: MEP Contractor is already Nirmaan, with its logo.",
           pins=[pin(mep, "Nirmaan, picked from the list.", "info"),
                 pin(logo_link if href else mep, f"Nirmaan's logo, the list's file (HTTP {status}).",
                     "info" if status == 200 else "must")])

    # c8: the Client box menu: Client first, then Other companies; names with tags.
    client = page.get_by_role("combobox", name="Client company")
    w.step(page, "c8", side, role, user, "Open the Client box's company menu.", click=client)
    page.wait_for_timeout(800)
    groups = menu_groups(page)
    stk = F["stk"]
    exp_own = sorted((s["stakeholder_name"] for s in stk if "Client" in s["types"]), key=str.lower)
    heads = [g["heading"] for g in groups]
    w.check("c8", role, "groups: \"Client\" then \"Other companies\"", str(heads),
            [h.lower() for h in heads] == ["client", "other companies"])
    own = groups[0]["options"] if groups else []
    w.check("c8", role, f"{len(exp_own)} companies with the Client Type in the first group (DB)", str(len(own)),
            len(own) == len(exp_own))
    first = page.get_by_role("option").first
    tags = option_tags(page, own[0]) if own else []
    w.step(page, "c8", side, role, user, f"Client box menu: {len(own)} Client companies first, then Other companies; each "
           "name on its own line with its Type tags.",
           pins=[pin(first, f"Name, then its Type tag(s): {[t['text'] for t in tags]}.", "info")])
    blur(page, "Set up TDS Repository")

    # Wheel scroll.
    client.click()
    page.wait_for_timeout(600)
    lb = page.locator('[id$="-listbox"]').last
    top0 = lb.evaluate("e => e.scrollTop")
    lb.hover()
    page.mouse.wheel(0, 400)
    page.wait_for_timeout(600)
    top1 = lb.evaluate("e => e.scrollTop")
    w.check("c8", role, "the mouse wheel scrolls the menu", f"scrollTop {top0} -> {top1}", top1 > top0)
    w.step(page, "c8", side, role, user, f"After a mouse-wheel turn over the menu: it scrolled ({top0} -> {top1} px).",
           pins=[pin(lb, f"Scrolled by the wheel: {top1} px.", "info" if top1 > top0 else "must")])
    blur(page, "Set up TDS Repository")

    # A two-Type company first in both its boxes, with one colour per Type.
    if TWO:
        for t in TWO["types"]:
            cb = page.get_by_role("combobox", name=f"{t} company")
            cb.click()
            page.wait_for_timeout(600)
            g = menu_groups(page)
            in_own = bool(g) and g[0]["heading"].lower() == t.lower() and TWO["stakeholder_name"] in g[0]["options"]
            w.check("c8", role, f"{TWO['stakeholder_name']} ({' + '.join(TWO['types'])}) in the first group of the {t} box",
                    f"first group {g[0]['heading'] if g else None!r}, listed {TWO['stakeholder_name'] in (g[0]['options'] if g else [])}",
                    in_own)
            opt = page.get_by_role("option").filter(has_text=TWO["stakeholder_name"]).first
            tg = option_tags(page, TWO["stakeholder_name"])
            colours = {x["cls"] for x in tg}
            w.check("c8", role, f"its tags: {TWO['types']}, one colour each", str(tg),
                    [x["text"] for x in tg] == TWO["types"] and len(colours) == len(tg))
            w.step(page, "c8", side, role, user, f"The {t} box: {TWO['stakeholder_name']} is listed in the {t} group.",
                   pins=[pin(opt, f"Two Types, two colours: {', '.join(TWO['types'])}.", "info")])
            blur(page, "Set up TDS Repository")
            page.wait_for_timeout(300)
    else:
        w.check("c8", role, "a company with two Types exists (DB)", "none", False, "should")

    # Fuzzy search: words in another order.
    # Fuzzy search: words in another order. Typing a name the list lacks also offers "+ Add", whose option the
    # menu's label renderer must handle; a crash there is recorded and the dialog reopened.
    multi = next((s["stakeholder_name"] for s in F["stk"] if len([x for x in s["stakeholder_name"].split() if len(x) >= 3]) >= 2
                  and s["stakeholder_name"].isascii()), None)
    if multi:
        words = [x for x in multi.split() if len(x) >= 3]
        q = f"{words[1][:4]} {words[0][:3]}".lower()
        if type_in_box(page, client, q, side, role, user, "c8", f"Type \"{q}\" (two part words, reversed) in the Client box"):
            found = [o.split("\n")[0].strip() for o in page.get_by_role("option").all_inner_texts()]
            w.check("c8", role, f"typing \"{q}\" (words reversed, part words) finds {multi}", str(found[:5]), multi in found)
            w.step(page, "c8", side, role, user, f"Fuzzy search: \"{q}\" finds \"{multi}\".",
                   pins=[pin(page.get_by_role("option").filter(has_text=multi).first if multi in found else client,
                             "Words in any order, part words.", "info" if multi in found else "must")])
            client.fill("")
            blur(page, "Set up TDS Repository")
        else:
            w.check("c8", role, f"typing \"{q}\" (words reversed, part words) finds {multi}", "the page crashed on typing", False)
        dlg = setup_dialog(page)
        client = page.get_by_role("combobox", name="Client company")

    # c9: a typed name that is not picked is refused.
    new = f"Zephyr Made-up Builders {RUN}"
    STATE["new"] = new
    typed = type_in_box(page, client, new, side, role, user, "c9", f"Type \"{new}\" in the Client box")
    dlg = setup_dialog(page)
    client = page.get_by_role("combobox", name="Client company")
    if typed:
        # Fix 57bfca0e8: the "+ Add '<typed>'" row is drawn on its own (no Type tags), in blue, and the page lives.
        add_opt = page.get_by_role("option", name=f"+ Add '{new}' as a new stakeholder")
        look = add_opt.first.evaluate("""o => { const s = o.querySelector('span') || o;
            return {color: getComputedStyle(s).color, cls: s.className, text: o.innerText.trim(),
                    tags: o.querySelectorAll('span span').length}; }""") if add_opt.count() else None
        rgb = re.match(r"rgba?\((\d+), (\d+), (\d+)", look["color"]) if look else None
        r_, _, b_ = map(int, rgb.groups()) if rgb else (0, 0, 0)
        blue = b_ > 150 and b_ > r_ + 60
        crashed = page.get_by_text("Oops! Something went wrong.").count()
        w.check("c8", role, f"typing \"{new}\" (not in the list) does not crash the page", f"error screen {crashed}",
                crashed == 0)
        w.check("c8", role, "the \"+ Add '<typed>' as a new stakeholder\" row shows", str(look and look["text"]), bool(look))
        w.check("c8", role, "that row is blue and drawn on its own (no Type tags under it)", str(look),
                blue and bool(look) and look["tags"] == 0)
        w.step(page, "c8", side, role, user, f"Typed \"{new}\", a name not in the list: no crash; the menu offers \"+ Add\".",
               pins=[pin(add_opt if add_opt.count() else client, f"+ Add row: {look and look['color']}, no tags.",
                         "info" if blue else "must")])
        blur(page, "Set up TDS Repository")
    else:
        w.check("c9", role, "a typed name can be typed into a box", "the page crashed on typing", False)
    conf = dlg.get_by_role("button", name="Confirm")
    w.step(page, "c9", side, role, user, "The Client box holds no picked company" + (f" (\"{new}\" was typed, not picked)"
           if typed else " (typing crashed, so nothing is typed)") + ". Confirm.", click=conf)
    page.wait_for_timeout(800)
    err = page.get_by_test_id("tds-setup-box-Client").get_by_text("Pick a company from the list, or add it")
    w.check("c9", role, "Confirm refused: \"Pick a company from the list, or add it\" under Client",
            f"{err.count()} message(s); dialog open {dlg.is_visible()}", err.count() == 1 and dlg.is_visible())
    w.step(page, "c9", side, role, user, "Refused: no company from the list in the Client box.",
           pins=[pin(err, "Pick a company from the list, or add it.", "info" if err.count() else "must")])

    # An existing name in other capitals is not offered as "+ Add" (no "+ Add" option, so no crash either).
    exist = F["stk"][0]["stakeholder_name"]
    if type_in_box(page, client, exist.swapcase(), side, role, user, "c9", f"Type \"{exist.swapcase()}\" in the Client box"):
        adds = page.get_by_role("option", name=re.compile(r"^\+ Add")).count()
        w.check("c9", role, f"\"{exist.swapcase()}\" (in the list as \"{exist}\") offers no \"+ Add\"", f"{adds} add option(s)",
                adds == 0)
        w.step(page, "c9", side, role, user, "A name already in the list, other capitals: only the company is offered.",
               pins=[pin(page.get_by_role("option").first if page.get_by_role("option").count() else client,
                         "No \"+ Add\": it must be picked.", "info" if adds == 0 else "must")])
        client.fill("")
        blur(page, "Set up TDS Repository")
    dlg = setup_dialog(page)
    client = page.get_by_role("combobox", name="Client company")

    # "+ Add '<typed>'" from the box: only reachable by typing.
    logo = png(out / "files" / "zephyr-logo.png", b"\x2a\x6f\xd0")
    from_box = False
    if typed:
        client.click()
        client.fill(new)
        page.wait_for_timeout(600)
        add_opt = page.get_by_role("option", name=f"+ Add '{new}' as a new stakeholder")
        w.step(page, "c9", side, role, user, "The menu offers to add the typed name. Click it.", click=add_opt)
        add = page.get_by_test_id("tds-add-stakeholder-dialog")
        add.wait_for()
        page.wait_for_timeout(500)
        pre = add.inner_text()
        nm = add.get_by_role("textbox", name="Stakeholder name").input_value()
        w.check("c9", role, "the add dialog opens with Type Client and the typed name",
                f"name {nm!r}; Client shown {'Client' in pre}", nm == new and "Client" in pre)
        from_box = True
    else:
        w.check("c9", role, "\"+ Add '<typed>' as a new stakeholder\" opens the add dialog with the box's Type",
                "not reachable: typing in a box crashes the page (see c8)", False)
        add_btn = dlg.get_by_role("button", name="Add TDS Stakeholder")
        w.step(page, "c9", side, role, user, "So the walk adds its company from the top-right \"Add TDS Stakeholder\".",
               click=add_btn)
        add = page.get_by_test_id("tds-add-stakeholder-dialog")
        add.wait_for()
        dis = add.get_by_role("button", name="Add", exact=True).is_disabled()
        w.check("c9", role, "top-right Add TDS Stakeholder: Add stays off until a Type is picked", f"disabled {dis}", dis)
        w.step(page, "c9", side, role, user, "Top-right \"Add TDS Stakeholder\": no Type yet, so Add is off.",
               pins=[pin(add.get_by_role("combobox", name="Stakeholder types"), "Types are asked for.", "info"),
                     pin(add.get_by_role("button", name="Add", exact=True), "Off until a Type is picked.", "info")])
        add.get_by_role("textbox", name="Stakeholder name").fill(new)
        tb = add.get_by_role("combobox", name="Stakeholder types")
        tb.click()
        tb.fill("Client")
        page.keyboard.press("Enter")
        blur(page, "Add TDS Stakeholder")
    types_box = add.get_by_role("combobox", name="Stakeholder types")
    types_box.click()
    types_box.fill("Architect")
    page.keyboard.press("Enter")
    blur(page, "Add TDS Stakeholder")
    add.locator('input[type="file"]').set_input_files(str(logo))
    page.wait_for_timeout(500)
    w.step(page, "c9", side, role, user, "Types Client + Architect (two Types); a made-up logo. Add.",
           click=add.get_by_role("button", name="Add", exact=True), pins=[pin(types_box, "Two Types.", "info")])
    add.wait_for(state="hidden", timeout=30_000)
    settle(page, 800)
    if not from_box:
        # Not picked by the add (the top-right adds to the list only): pick it from the Client menu.
        client.click()
        page.wait_for_timeout(600)
        page.get_by_role("option").filter(has=page.get_by_text(new, exact=True)).first.click()
        page.wait_for_timeout(400)
    picked = page.get_by_test_id("tds-setup-box-Client").inner_text()
    st = db_json(a.after, "c9_added", SETTING_STATE, "-", json.dumps([new]))["stk"][new]
    w.check("c9", role, "the new company is picked in the Client box" + ("" if from_box else " (picked from the menu)"),
            picked, new in picked)
    w.check("c9", "DB", "the new company is in the list with Types Client + Architect and a logo",
            str(st and {"types": st["types"], "logo": st["logo"]}), bool(st) and st["types"] == ["Client", "Architect"] and bool(st["logo"]))
    STATE["new_id"] = st and st["name"]
    w.step(page, "c9", side, role, user, "The walk's company is picked in the Client box, with its logo.",
           pins=[pin(page.get_by_test_id("tds-setup-box-Client"), f"{new}: picked.", "info")])

    # Top-right Add TDS Stakeholder refuses a name already in the list (other capitals).
    page.get_by_role("button", name="Add TDS Stakeholder").click()
    add = page.get_by_test_id("tds-add-stakeholder-dialog")
    add.wait_for()
    add.get_by_role("textbox", name="Stakeholder name").fill(new.upper())
    if from_box:
        dis = add.get_by_role("button", name="Add", exact=True).is_disabled()
        w.check("c9", role, "top-right Add TDS Stakeholder: Add stays off until a Type is picked", f"disabled {dis}", dis)
    tb = add.get_by_role("combobox", name="Stakeholder types")
    tb.click()
    tb.fill("Consultant")
    page.keyboard.press("Enter")
    blur(page, "Add TDS Stakeholder")
    w.step(page, "c9", side, role, user, f"The same company in capitals (\"{new.upper()}\") with a Type. Add.",
           click=add.get_by_role("button", name="Add", exact=True))
    toast = page.get_by_text("Could not add")
    try:
        toast.first.wait_for(timeout=10_000)
    except Exception:  # noqa: BLE001
        pass
    w.check("c9", role, "a name already in the list (other capitals) is refused", f"\"Could not add\" shown {toast.count() > 0}",
            toast.count() > 0)
    w.step(page, "c9", side, role, user, "Refused: the name is already in the list.",
           pins=[pin(toast.first if toast.count() else add, "Could not add: already in the list.", "info" if toast.count() else "must")])
    if add.is_visible():
        add.get_by_role("button", name="Cancel").click()
        add.wait_for(state="hidden")

    # Pick a company in each remaining box (the first of its own group); then Confirm (c11).
    for t in ("Project Manager", "Architect", "Consultant", "GC Contractor"):
        cb = page.get_by_role("combobox", name=f"{t} company")
        cb.click()
        page.wait_for_timeout(500)
        g = menu_groups(page)
        withlogo = next((s["stakeholder_name"] for s in sorted(F["stk"], key=lambda s: s["stakeholder_name"].lower())
                         if t in s["types"] and s["logo"]), None)
        name = withlogo or (g[0]["options"][0] if g else None)
        page.get_by_role("option").filter(has=page.get_by_text(name, exact=True)).first.click()
        page.wait_for_timeout(300)
    if TRIAL:
        dlg.get_by_role("button", name="Cancel").click()
        return
    w.step(page, "c11", side, role, user, "Every box picked from the list (MEP stays Nirmaan). Confirm.",
           click=dlg.get_by_role("button", name="Confirm"))
    dlg.wait_for(state="hidden", timeout=90_000)
    settle(page, 2000)
    state = db_json(a.after, "c11_first_setup", SETTING_STATE, UNSET, json.dumps([new, NIR["name"] if NIR else "-"]))
    STATE["first_state"] = state
    s = state["setting"]
    w.check("c11", "DB", "the setup is saved with the walk's company as Client", str(s and s["client_name"]),
            bool(s) and s["client_name"] == new)
    LOGOS = ["client_logo", "mananger_logo", "architect_logo", "consultant_logo", "gc_contractor_logo", "mep_contractorlogo"]
    stk_files = {f["name"] for st in state["stk"].values() if st for f in st["files"]}
    ok = []
    for lf in LOGOS:
        url = s and s.get(lf)
        files = state["files"].get(lf, [])
        ok.append((lf, bool(url), len(files), bool(files) and all(f["name"] not in stk_files for f in files)))
    w.check("c11", "DB", "every box with a logo names a File attached to this Project TDS Setting (a copy, not the "
            "company's File)", str(ok), bool(s) and all(u and n and d for _, u, n, d in ok if u) and any(u for _, u, _, _ in ok))
    missing = [lf for lf, u, _, _ in ok if not u]
    if missing:
        w.check("c11", "DB", "every picked company with a logo got one on the project", f"no logo on {missing}",
                False, "should")
    w.step(page, "c11", side, role, user, "Saved: the view shows the picked companies and their copied logos.",
           pins=[pin(page.get_by_text(new).first, "The walk's company, as Client.", "info")])


# ---------------------------------------------------------------- after: PMO


def after_pmo() -> None:
    side, role, user = "after", "PMO Executive", a.pmo
    with session(a.after, user, a.password) as (page, _):
        # c3 on the pair with most cases.
        open_tds(page, C3["target"], "c3", side, role, user)
        dlg = open_import(page)
        cb = dlg.get_by_role("combobox", name="Source project")
        cb.click()
        page.wait_for_timeout(800)
        opts = [o.strip() for o in page.get_by_role("option").all_inner_texts()]
        cur = N.get(C3["target"])
        now = sources_now("pmo", user, C3["target"])
        w.check("c2", role, f"{len(now['names'])} projects: every TDS setup but this one, DB read now ({now['n_all']} setups; "
                f"{F['pmo_settings_n']} at the run's start, the walk's own first setup since counted in)", str(len(opts)),
                len(opts) == len(now["names"]))
        w.check("c2", role, "the menu's names are the DB's", str(sorted(set(opts) ^ set(now["names"]))) or "same",
                sorted(opts) == now["names"])
        w.check("c2", role, f"the current project ({cur}) is not offered", str(cur in opts), cur not in opts)
        w.step(page, "c2", side, role, user, f"As PMO the Source project menu lists {len(opts)} projects by name; "
               f"{cur} itself is not one.", pins=[pin(page.get_by_role("option").first, "By project name.", "info")])
        blur(page, "Import TDS from Other Project")
        pick_source(page, dlg, C3["source"])
        rows = import_rows(dlg)
        exp = [r for r in C3["rows"] if r["block"] != "legacy"]
        from collections import Counter
        ce, cs = Counter(r["block"] or "" for r in exp), Counter(r["block"] for r in rows)
        w.check("c3", role, f"verdicts as the DB rules give them: {dict(ce)}", str(dict(cs)), ce == cs)
        labels = {"onProject": "Already on this project", "clientRejected": "Rejected by Client on this project",
                  "notInRepository": "No longer in TDS Repository", "itemGone": "TDS Item no longer exists",
                  "datasheetMissing": "Datasheet missing"}
        pins = []
        for b, label in labels.items():
            ex = next((r for r in exp if r["block"] == b), None)
            if not ex:
                anywhere = {"datasheetMissing": F["datasheet_missing_anywhere"], "notInRepository": F["not_in_repo_anywhere"]}
                w.check("c3", "DB", f"recorded: the data has no \"{label}\" case to walk",
                        f"none on this pair; {anywhere[b]} in every source" if b in anywhere else "none on this pair",
                        True, "info")
                continue
            row = row_of(dlg, ex["item"], ex["make"])
            seen = [r for r in rows if r["block"] == b]
            w.check("c3", role, f"\"{label}\" rows greyed with that label, tick disabled",
                    f"{len(seen)} rows; labelled {all(label in r['text'] for r in seen)}; disabled {all(r['disabled'] for r in seen)}",
                    all(label in r["text"] and r["disabled"] for r in seen))
            pins.append((b, row, label))
        pick = next((r for r in exp if r["kind"] == "pick" and not r["block"]), None)
        if pick:
            pins.insert(0, ("pick", row_of(dlg, pick["item"], pick["make"]), "A Repository pick: tickable."))
        for b, row, label in pins:
            w.step(page, "c3", side, role, user, f"{N[C3['source']]} into {N[C3['target']]}: a \"{label}\" row.",
                   pins=[pin(row, label, "info")])
        nmr = next((r for r in exp if r["kind"] == "newMake"), None)
        if nmr:
            b = row_of(dlg, nmr["item"], nmr["make"]).get_by_test_id("tds-request-type-badge")
            bt = b.inner_text() if b.count() else ""
            cls = b.get_attribute("class") if b.count() else ""
            w.check("c4", role, "a New Make row shows the blue NEW MAKE badge in the dialog", f"{bt!r} {cls}",
                    bt.upper() == "NEW MAKE" and "sky" in (cls or ""))
            w.step(page, "c4", side, role, user, "A New Make row in the dialog: the blue NEW MAKE badge.",
                   pins=[pin(b if b.count() else row_of(dlg, nmr["item"], nmr["make"]), "NEW MAKE (blue).", "info")])
        dlg.get_by_role("button", name="Cancel").click()
        dlg.wait_for(state="hidden")
        page.get_by_role("button", name="Back to TDS History").click()

        # c5 as PMO and c6 on the PM's target.
        open_tds(page, C5["target"])
        dlg = open_import(page)
        pick_source(page, dlg, C5["source"])
        r0 = next(r for r in C5["pmo_rows"] if r["kind"] in ("custom", "newMake"))
        tick = dlg.get_by_role("checkbox", name=f"Tick {r0['item']} ({r0['make']})")
        dis = tick.is_disabled()
        w.check("c5", role, "as PMO the same Admin/PMO-only row is tickable", f"disabled {dis}", not dis)
        if r0["kind"] == "custom":
            row0 = row_of(dlg, r0["item"], r0["make"])
            blk = row0.first.get_attribute("data-blocked") if row0.count() else "(row not found)"
            w.check("c3", role, f"a Project Custom row ({r0['item']}; the server sends it no TDS Item name) is not greyed "
                    "\"TDS Item no longer exists\"", f"block {blk!r}; tick disabled {dis}", row0.count() > 0 and blk != "itemGone" and not dis)
        badge = row_of(dlg, r0["item"], r0["make"]).get_by_test_id("tds-request-type-badge")
        cls = badge.get_attribute("class") if badge.count() else ""
        w.check("c4", role, "the Project Custom row shows the yellow PROJECT CUSTOM badge in the dialog",
                f"{badge.inner_text() if badge.count() else ''!r} {cls}",
                r0["kind"] != "custom" or ("amber" in (cls or "") and badge.inner_text().upper() == "PROJECT CUSTOM"))
        w.step(page, "c5", side, role, user, f"As PMO, {N[C5['source']]}'s {r0['kind']} row is tickable.",
               pins=[pin(row_of(dlg, r0["item"], r0["make"]), "Tickable for PMO; PROJECT CUSTOM badge.", "info")])
        dlg.get_by_role("button", name="Cancel").click()
        dlg.wait_for(state="hidden")
        send_cart(page, side, role, user)
        if SEL and "c12" not in SEL:
            pass  # a partial run: old_setup re-saves an unrelated project's setup, so it runs only when c12 is walked
        elif F["c12"]:
            old_setup(page, side, role, user)
        else:
            w.status("c12", "not_walked", "no setup from before the list with every switched-on box named")
        # c13 as PMO.
        open_repo_tab(page, "c13", side, role, user)
        acts = page.get_by_test_id("tds-stakeholders-manager").locator('button[title^="Edit "], button[title^="Delete "]').count()
        w.check("c13", role, "PMO sees no Edit or Delete", f"{acts} buttons", acts == 0)
        hdr = page.get_by_test_id("tds-stakeholders-manager").get_by_text("Actions", exact=True).count()
        add_btn = page.get_by_role("button", name="Add TDS Stakeholder")
        w.step(page, "c13", side, role, user, "As PMO: the list with no Actions column. Add TDS Stakeholder.", click=add_btn,
               pins=[pin(page.get_by_test_id("tds-stakeholders-manager").locator("thead"),
                         f"No Actions column ({hdr} found).", "info" if hdr == 0 else "must")])
        add = page.get_by_test_id("tds-add-stakeholder-dialog")
        add.wait_for()
        pname = f"Quasar Made-up Studio {RUN}"
        tb = add.get_by_role("combobox", name="Stakeholder types")
        tb.click()
        tb.fill("Consultant")
        page.keyboard.press("Enter")
        blur(page, "Add TDS Stakeholder")
        add.get_by_role("textbox", name="Stakeholder name").fill(pname)
        w.step(page, "c13", side, role, user, f"PMO adds \"{pname}\" (Consultant). Add.",
               click=add.get_by_role("button", name="Add", exact=True))
        add.wait_for(state="hidden", timeout=30_000)
        settle(page, 1500)
        st = db_json(a.after, "c13_pmo_added", SETTING_STATE, "-", json.dumps([pname]))["stk"][pname]
        w.check("c13", "DB", "PMO's company is in the list with Type Consultant", str(st and st["types"]),
                bool(st) and st["types"] == ["Consultant"])
        STATE["pmo_added"] = pname


def send_cart(page, side: str, role: str, user: str) -> None:
    """c6, c4 (cart): import a pick + a custom row, then a New Make row, into the PM target; BOQ Ref; Send."""
    P, NM = C6["picks"], C6["newmake"]
    if not P:
        w.status("c6", "not_walked", "no source holds both an importable pick and a Project Custom row for the target")
        return
    dlg = open_import(page)
    pick_source(page, dlg, P["source"])
    dlg.get_by_role("combobox", name="Work Package filter")  # present
    for r in (P["pick"], P["custom"]):
        cb = dlg.get_by_role("checkbox", name=f"Tick {r['item']} ({r['make']})").first
        cb.scroll_into_view_if_needed()
        cb.click()
    cnt = dlg.get_by_test_id("tds-import-ticked-count").inner_text()
    w.check("c6", role, "2 ticked", cnt, cnt.startswith("2 "))
    w.step(page, "c6", side, role, user, f"From {N[P['source']]}: tick a Repository pick ({P['pick']['item']}) and a Project "
           f"Custom row ({P['custom']['item']}). Add to cart.", click=dlg.get_by_role("button", name="Add to cart"),
           pins=[pin(dlg.get_by_test_id("tds-import-ticked-count"), cnt, "info")])
    dlg.wait_for(state="hidden", timeout=90_000)
    settle(page, 1000)
    if NM:
        dlg = open_import(page, from_form=True)
        pick_source(page, dlg, NM["source"])
        cb = dlg.get_by_role("checkbox", name=f"Tick {NM['row']['item']} ({NM['row']['make']})").first
        cb.scroll_into_view_if_needed()
        cb.click()
        w.step(page, "c6", side, role, user, f"Import again, from the form: {N[NM['source']]}'s New Make row "
               f"{NM['row']['item']}. Add to cart.", click=dlg.get_by_role("button", name="Add to cart"))
        dlg.wait_for(state="hidden", timeout=90_000)
        settle(page, 1000)
    gone_case(page, side, role, user)
    refs = page.get_by_test_id("tds-cart-boq-ref")
    n = refs.count()
    exp_n = 3 if NM else 2
    w.check("c6", role, f"{exp_n} rows in the cart, each with an editable BOQ Ref", f"{n} BOQ Ref boxes", n == exp_n)
    mx = refs.first.get_attribute("maxlength")
    w.check("c6", role, "BOQ Ref takes 500 characters at most", f"maxlength {mx}", mx == "500")
    refs.nth(0).fill("Made-up BOQ 4.2\nsecond line")
    refs.nth(1).fill("X" * 520)
    v1 = refs.nth(1).input_value()
    w.check("c6", role, "520 characters typed keep 500", str(len(v1)), len(v1) == 500, "should")
    refs.nth(1).fill("Made-up BOQ 7.1")
    if n > 2:
        refs.nth(2).fill("Made-up BOQ 9.9")
    # The badges the cart's rows call for, from the kinds the walk put in it (a pick has none).
    BADGE = {"custom": ("PROJECT CUSTOM", "amber"), "newMake": ("NEW MAKE", "sky")}
    kinds = [P["pick"]["kind"], P["custom"]["kind"]] + ([NM["row"]["kind"]] if NM else [])
    want = sorted(BADGE[k][0] for k in kinds if k in BADGE)
    cart_badges = page.locator("table").get_by_test_id("tds-request-type-badge")
    seen = [(b.inner_text().strip().upper(), b.get_attribute("class") or "") for b in cart_badges.all()]
    badges = sorted(t for t, _ in seen)
    w.check("c4", role, f"the cart holds both kinds, Project Custom and New Make (importable New Make rows whose TDS Item "
            f"exists, in every source: {F['newmake_live_anywhere']})", f"cart kinds {kinds}",
            "custom" in kinds and "newMake" in kinds, "should")
    w.check("c4", role, f"the cart's badges are those of its rows: {want}", str(badges), badges == want)
    w.check("c4", role, "each badge in its colour (PROJECT CUSTOM amber, NEW MAKE sky blue)",
            str([(t, c) for t, c in seen]),
            all(any(BADGE[k][1] in c for k in BADGE if BADGE[k][0] == t) for t, c in seen) and bool(seen))
    w.step(page, "c4", side, role, user, f"The cart: {len(kinds)} rows ({', '.join(kinds)}); the imported rows keep their "
           "badges.", pins=[pin(cart_badges.nth(i), t, "info") for i, (t, _) in enumerate(seen)])
    since = db_json(a.after, "c6_clock", "import json, frappe\nprint('JSON ' + json.dumps(str(frappe.utils.now_datetime())))")
    srcs = [P["pick"]["name"], P["custom"]["name"]] + ([NM["row"]["name"]] if NM else [])
    pre = db_json(a.after, "c6_sources_before", SENT_ROWS, C6["target"], since, json.dumps(srcs))
    send = page.get_by_role("button", name="Send For Approval")
    if TRIAL:
        w.status("c6", "not_walked", "trial run: Send not clicked")
        return
    gone = C6.get("gone")
    w.step(page, "c3" if gone else "c6", side, role, user, "Every cart row's BOQ Ref typed (one on two lines); the cart "
           "holds no row whose TDS Item is gone. Send For Approval.", click=send,
           pins=[pin(refs.first, "Multi-line BOQ Ref, editable.", "info")])
    page.get_by_text(re.compile("^(Request Submitted|Submission Failed)$")).first.wait_for(timeout=90_000)
    failed = page.get_by_text("Submission Failed", exact=True)
    if failed.count():
        why = failed.first.locator("xpath=..").inner_text().replace("\n", " ")
        w.check("c6", role, "Send For Approval creates the rows", f"the app said: {why}", False)
        w.check("c3", role, "a cart without the TDS-Item-gone row sends", f"the app said: {why}", False)
        w.step(page, "c3", side, role, user, "Send refused.", pins=[pin(failed.first, why[:300], "must")])
        db_json(a.after, "c6_after_refusal", SENT_ROWS, C6["target"], since, json.dumps(srcs))
        return
    settle(page, 1500)
    post = db_json(a.after, "c6_sent", SENT_ROWS, C6["target"], since, json.dumps(srcs))
    rows = post["rows"]
    rids = {r["tds_request_id"] for r in rows}
    w.check("c6", "DB", f"{exp_n} new rows on {N[C6['target']]}, Pending (New for a New Make), one new Request ID",
            str([(r["tds_item_name"], r["tds_status"], r["tds_request_id"]) for r in rows]),
            len(rows) == exp_n and len(rids) == 1 and all(r["tds_status"] in ("Pending", "New") for r in rows))
    w.check("c6", "DB", "the two-line BOQ Ref is stored", str([r["tds_boq_line_item"] for r in rows]),
            any(r["tds_boq_line_item"] == "Made-up BOQ 4.2\nsecond line" for r in rows))
    src_files = {f["name"] for s in post["sources"].values() for f in s["files"]}
    for r in rows:
        if (r["tds_item_id"] or "").startswith("PCUS-") or r["tds_status"] == "New":
            fs = r["files"]
            w.check("c6", "DB", f"{r['tds_item_name']}: its datasheet is a new File attached to the new row",
                    str(fs), bool(fs) and all(f["name"] not in src_files for f in fs) and any(f["file_url"] == r["tds_attachment"] for f in fs))
    same = all(pre["sources"][k]["row"] == post["sources"][k]["row"] and pre["sources"][k]["files"] == post["sources"][k]["files"]
               for k in srcs)
    w.check("c6", "DB", "the source rows and their Files are unchanged", str(same), same)
    w.check("c3", "DB", f"a cart without the TDS-Item-gone row sends: {exp_n} new rows, one Request ID",
            str([(r["tds_item_name"], r["tds_status"], r["tds_request_id"]) for r in rows]),
            len(rows) == exp_n and len(rids) == 1)
    w.step(page, "c3" if gone else "c6", side, role, user, "Sent: TDS History shows the new request.",
           pins=[pin(page.get_by_text(next(iter(rids)) if rids else "Pending").first, f"Request {sorted(rids)}.", "info")])


def gone_case(page, side: str, role: str, user: str) -> None:
    """A row whose TDS Item no longer exists (New Make, its TDS Item deleted): greyed "TDS Item no longer exists" since
    57bfca0e8, its tick off. Shown from the Create New Request form, with the cart already filled; nothing is added."""
    G = C6.get("gone")
    w.check("c3", "DB", "rows whose TDS Item no longer exists (verdict itemGone), in every source",
            f"{F['gone_rows_anywhere']} ({F['gone_newmake_anywhere']} of them New Make)", True, "info")
    if not G:
        w.check("c3", "DB", "a source with a TDS-Item-gone row to walk", "none in this data", False, "should")
        return
    item, make = G["row"]["item"], G["row"]["make"]
    dlg = open_import(page, from_form=True)
    pick_source(page, dlg, G["source"])
    row = row_of(dlg, item, make)
    tick = dlg.get_by_role("checkbox", name=f"Tick {item} ({make})").first
    label = "TDS Item no longer exists"
    rows = import_rows(dlg)
    gone_seen = [r for r in rows if r["block"] == "itemGone"]
    w.check("c3", role, f"{N.get(G['source'])}: {G['n']} row(s) whose TDS Item is gone, greyed \"{label}\", tick off (DB "
            f"port of importVerdict)", f"{len(gone_seen)} greyed; labelled {all(label in r['text'] for r in gone_seen)}; "
            f"disabled {all(r['disabled'] for r in gone_seen)}",
            len(gone_seen) == G["n"] and all(label in r["text"] and r["disabled"] for r in gone_seen))
    dis = tick.is_disabled() if tick.count() else None
    w.check("c3", role, f"{item} ({make}): its tick is off", f"disabled {dis}", dis is True)
    w.step(page, "c3", side, role, user, f"{N.get(G['source'])}: {item} ({make}) is a New Make whose TDS Item was deleted. "
           f"Greyed \"{label}\".", pins=[pin(row, f"{label}: tick off.", "info" if dis else "should")])
    dlg.get_by_role("button", name="Cancel").click()
    dlg.wait_for(state="hidden")
    settle(page, 600)


def old_setup(page, side: str, role: str, user: str) -> None:
    old = F["c12"]
    pid = old["tds_project_id"]
    page.get_by_role("button", name="Back to TDS History").click() if page.get_by_role("button", name="Back to TDS History").is_visible() else None
    open_tds(page, pid)
    edit = page.get_by_role("button", name="Edit Details")
    w.step(page, "c12", side, role, user, f"{N.get(pid)} was set up before the list (typed names). Edit Details.", click=edit)
    dlg = setup_dialog(page)
    settle(page, 1200)
    shown = page.get_by_test_id("tds-setup-box-Client").inner_text()
    w.check("c12", role, f"the saved Client name \"{old['client_name']}\" shows", shown, (old["client_name"] or "") in shown)
    w.step(page, "c12", side, role, user, "The saved names show in the boxes. Confirm without picking anything.",
           click=dlg.get_by_role("button", name="Confirm"),
           pins=[pin(page.get_by_test_id("tds-setup-box-Client"), f"Saved name: {old['client_name']}.", "info")])
    try:
        dlg.wait_for(state="hidden", timeout=60_000)
        closed = True
    except Exception:
        closed = False
    errs = page.get_by_text("Pick a company from the list, or add it").count()
    w.check("c12", role, "Confirm works without picking", f"dialog closed {closed}; {errs} refusal(s)", closed and errs == 0)
    st = db_json(a.after, "c12_after", SETTING_STATE, pid)["setting"]
    keys = ["client_name", "manager_name", "architect_name", "data_tjxu", "gc_contractor_name", "mep_contractor_name",
            "client_logo", "mananger_logo", "architect_logo", "consultant_logo", "gc_contractor_logo", "mep_contractorlogo"]
    diff = {k: (old.get(k), st.get(k)) for k in keys if (old.get(k) or None) != (st.get(k) or None)}
    w.check("c12", "DB", "names and logos unchanged", str(diff) or "{}", not diff)
    w.step(page, "c12", side, role, user, "Saved, with the old names as they were.",
           pins=[pin(page.get_by_text(old["client_name"]).first if old["client_name"] else page.locator("h1").first,
                     "Unchanged.", "info")])


# ---------------------------------------------------------------- after: Admin


def after_admin() -> None:
    side, role, user = "after", "Admin", a.admin
    new = STATE.get("new")
    with session(a.after, user, a.password) as (page, _):
        # c11 edit: replace one box's logo; a switched-off box with a picked company keeps its logo.
        ep = UNSET if STATE.get("first_state", {}).get("setting") else C5["target"] if TRIAL else None
        if ep and new:
            before = db_json(a.after, "c11_edit_before", SETTING_STATE, ep, json.dumps([new]))
            open_tds(page, ep, "c11", side, role, user)
            page.get_by_role("button", name="Edit Details").click()
            dlg = setup_dialog(page)
            settle(page, 1200)
            # c8 edit: the GC Contractor menu groups.
            cb = page.get_by_role("combobox", name="GC Contractor company")
            cb.click()
            page.wait_for_timeout(600)
            g = menu_groups(page)
            w.check("c8", role, "in edit, the GC Contractor box lists GC Contractor companies first", str([x["heading"] for x in g]),
                    bool(g) and g[0]["heading"].lower() == "gc contractor")
            w.step(page, "c8", side, role, user, "Edit Details on a set-up project: the GC Contractor menu, own Type first.",
                   pins=[pin(page.locator('[id$="-listbox"]').last, f"Groups: {[x['heading'] for x in g]}.", "info")])
            blur(page, "Set up TDS Repository")
            # Replace the Client logo for this project.
            other = png(out / "files" / "zephyr-logo-project-only.png", b"\xd0\x3b\x45")
            box_card(page, "Client").locator('input[type="file"]').first.set_input_files(str(other))
            page.wait_for_timeout(600)
            # Architect: pick another company, then switch the box off.
            arch = page.get_by_role("combobox", name="Architect company")
            arch.click()
            page.wait_for_timeout(500)
            alt = next((s["stakeholder_name"] for s in F["stk"] if "Architect" in s["types"] and s["logo"]
                        and s["stakeholder_name"] != before["setting"]["architect_name"]), None)
            if alt:
                page.get_by_role("option").filter(has=page.get_by_text(alt, exact=True)).first.click()
            else:
                blur(page, "Set up TDS Repository")
            switch = box_card(page, "Architect").get_by_role("switch")
            switch.click()
            page.wait_for_timeout(400)
            w.step(page, "c11", side, role, user, f"Replace the Client logo (this project only); pick {alt} as Architect "
                   "then switch Architect off. Confirm.", click=None if TRIAL else dlg.get_by_role("button", name="Confirm"),
                   pins=[pin(box_card(page, "Client").get_by_text(other.name).first, "Client logo replaced here.", "info"),
                         pin(switch, "Architect switched off.", "info")])
            if TRIAL:
                dlg.get_by_role("button", name="Cancel").click()
                dlg.wait_for(state="hidden")
            dlg.wait_for(state="hidden", timeout=90_000)
            settle(page, 1500)
            aft = db_json(a.after, "c11_edit_after", SETTING_STATE, ep, json.dumps([new]))
            b, x = before["setting"], aft["setting"]
            w.check("c11", "DB", "the project's Client logo changed, to a File of this setting",
                    f"{b['client_logo']} -> {x['client_logo']}; files {aft['files'].get('client_logo')}",
                    b["client_logo"] != x["client_logo"] and bool(aft["files"].get("client_logo")))
            sb, sa = before["stk"][new], aft["stk"][new]
            w.check("c11", "DB", "the company's own logo is unchanged", f"{sb and sb['logo']} -> {sa and sa['logo']}",
                    bool(sb) and sb["logo"] == sa["logo"])
            w.check("c11", "DB", "the switched-off Architect box kept its logo field", f"{b['architect_logo']} -> {x['architect_logo']}",
                    b["architect_logo"] == x["architect_logo"])
            w.check("c11", "DB", "the switched-off Architect box: what its name became (informational)",
                    f"{b['architect_name']} -> {x['architect_name']}; enabled {x['enable_architect']}", True, "info")
            w.step(page, "c11", side, role, user, "Saved: this project's Client logo is the new one.",
                   pins=[pin(page.get_by_text(new).first, "Client: the walk's company.", "info")])
            STATE["edit_state"] = aft
        else:
            w.check("c11", role, "the first setup ran (needed for the edit)", "no", False)
        # c13 as Admin.
        open_repo_tab(page, "c13", side, role, user)
        tot = table_total(page)
        n_db = db_json(a.after, "c13_count", "import json, frappe\nprint('JSON ' + json.dumps(frappe.db.count('TDS Stakeholders')))")
        w.check("c13", role, f"{n_db} companies (DB)", str(tot), tot == n_db)
        mgr = page.get_by_test_id("tds-stakeholders-manager")
        two_row = mgr.locator("tbody tr").filter(has_text=TWO["stakeholder_name"]).first if TWO else None
        edits = mgr.locator('button[title^="Edit "]').count()
        w.check("c13", role, "Admin has Edit and Delete on each row", f"{edits} Edit buttons", edits > 0)
        if TWO:
            mgr.get_by_role("textbox").first.fill(TWO["stakeholder_name"])
            page.wait_for_timeout(1800)
            tags = two_row.locator("td").nth(2).inner_text().split("\n")
            w.check("c13", role, f"{TWO['stakeholder_name']}: Types column shows {TWO['types']}", str(tags),
                    [t.strip() for t in tags if t.strip()] == TWO["types"])
            w.check("c13", role, f"search by Name \"{TWO['stakeholder_name']}\" finds it",
                    str(table_total(page)), table_total(page) >= 1)
            w.step(page, "c13", side, role, user, f"Search by Name: {TWO['stakeholder_name']}, with both Types as tags.",
                   pins=[pin(two_row.locator("td").nth(2), "Every Type as a coloured tag.", "info"),
                         pin(two_row.locator('button[title^="Edit "]'), "Admin: Edit and Delete.", "info")])
            mgr.get_by_role("textbox").first.fill("")
            page.wait_for_timeout(1500)
        # Type filter. Architect then Consultant picked at once after it (the 12-04 walk saw 20 against 40: a load asked
        # for while another ran was dropped; fix 57bfca0e8), three times; then one Type, then three.
        tf = mgr.get_by_role("combobox", name="Type filter")

        def filter_by(types: list[str], tag: str) -> tuple[int, int, int, list[str]]:
            for t in types:
                tf.click()
                tf.fill(t)
                page.keyboard.press("Enter")
            page.keyboard.press("Escape")
            exp = db_json(a.after, f"c13_types_{tag}", TYPE_COUNT, json.dumps(types))
            got = table_total(page)
            page.wait_for_timeout(5000)
            again = table_total(page)
            return exp, got, again, mgr.locator('[class*="multiValue"]').all_inner_texts()

        def clear_filter(n: int) -> None:
            tf.click()
            for _ in range(n):
                page.keyboard.press("Backspace")
            page.keyboard.press("Escape")
            table_total(page)

        runs = [["Architect", "Consultant"]] * 3 + [["Architect"], ["Architect", "Consultant", "Client"]]
        counts = []
        for i, types in enumerate(runs, 1):
            exp, got, again, chips = filter_by(types, str(i))
            counts.append((types, exp, got, again))
            label = " + ".join(types) + (f" (try {i} of 3, the second Type picked at once)" if i <= 3 else "")
            w.check("c13", role, f"Type filter {label}: {exp} companies having any of them (DB now)",
                    f"{got} when settled, {again} 5 s later; chips {chips}", got == exp == again)
            if i in (1, 4, 5) or got != exp or again != exp:
                w.step(page, "c13", side, role, user, f"Type filter {label}: {again} companies (DB: {exp}).",
                       pins=[pin(tf, f"{' + '.join(types)}: {again} (DB {exp}).", "info" if got == exp == again else "must")])
            clear_filter(len(types))
        STATE["c13_filter_counts"] = counts
        # No logo.
        nol = mgr.get_by_text("Only companies with no logo")
        nol.click()
        got = table_total(page)
        exp = F["no_logo"] + (1 if STATE.get("pmo_added") else 0)
        w.check("c13", role, f"only companies with no logo: {exp} (DB, incl. PMO's add)", str(got), got == exp)
        w.step(page, "c13", side, role, user, f"\"Only companies with no logo\": {got}.",
               pins=[pin(nol, f"{got} without a logo.", "info")])
        nol.click()
        page.wait_for_timeout(1200)
        # Customer facet.
        cust = mgr.locator("thead th").filter(has_text="Customer").locator("svg").first
        w.step(page, "c13", side, role, user, "Open the Customer facet.", click=cust)
        page.wait_for_timeout(1000)
        has_none = page.get_by_role("option").filter(has_text="No customer").count()
        opts = page.get_by_role("option").all_inner_texts()
        w.check("c13", role, f"Customer facet offers \"No customer\" (companies with a customer: {F['with_customer']})",
                str(opts[:6]), has_none > 0)
        w.step(page, "c13", side, role, user, "The Customer facet.",
               pins=[pin(page.get_by_role("option").filter(has_text="No customer").first if has_none else cust,
                         "No customer bucket.", "info" if has_none else "should")])
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        # Search by ID.
        some = F["stk"][3]
        sel = mgr.get_by_role("combobox").filter(has_text=re.compile(r"^\s*(Name|ID)\s*$")).first
        try:
            sel.click()
            page.get_by_role("option", name="ID").click()
            mgr.get_by_role("textbox").first.fill(some["name"])
            page.wait_for_timeout(1800)
            got = table_total(page)
            first_name = mgr.locator("tbody tr").first.inner_text()
            w.check("c13", role, f"search by ID {some['name']} finds {some['stakeholder_name']}", f"{got}: {first_name[:60]!r}",
                    got == 1 and some["stakeholder_name"] in first_name)
            w.step(page, "c13", side, role, user, f"Search by ID: {some['name']}.",
                   pins=[pin(mgr.locator("tbody tr").first, some["stakeholder_name"], "info")])
            mgr.get_by_role("textbox").first.fill("")
            sel.click()
            page.get_by_role("option", name="Name").click()
            page.wait_for_timeout(1200)
        except Exception as e:  # noqa: BLE001
            w.check("c13", role, "search by ID", f"could not drive the field picker: {type(e).__name__}", False, "should")
        # Export.
        exp_btn = page.get_by_role("button", name="Export").first
        try:
            with page.expect_download(timeout=30_000) as dl:
                w.step(page, "c13", side, role, user, "Export.", click=exp_btn)
                page.wait_for_timeout(1000)
                menu = page.get_by_role("menuitem").first
                if menu.count():
                    menu.click()
            fn = dl.value.suggested_filename
            keep = out / "files" / fn
            keep.parent.mkdir(exist_ok=True)
            dl.value.save_as(str(keep))
            lines = keep.read_text(encoding="utf-8-sig", errors="replace").splitlines() if fn.endswith(".csv") else []
            w.check("c13", role, "Export downloads a file", f"{fn}; {max(len(lines) - 1, 0)} data lines", True)
        except Exception as e:  # noqa: BLE001
            w.check("c13", role, "Export downloads a file", f"no download: {type(e).__name__}", False)
            page.keyboard.press("Escape")

        # c14: a seeded two-Type company: the Types field shows both (view only, Cancel).
        if TWO:
            mgr.get_by_role("textbox").first.fill(TWO["stakeholder_name"])
            page.wait_for_timeout(1800)
            eb = mgr.locator(f'button[title="Edit {TWO["stakeholder_name"]}"]').first
            w.step(page, "c14", side, role, user, f"Edit {TWO['stakeholder_name']} (a company with two Types).", click=eb)
            ed = page.get_by_test_id("tds-edit-stakeholder-dialog")
            ed.wait_for()
            page.wait_for_timeout(600)
            chips = ed.locator('[class*="multiValue"]').all_inner_texts()
            w.check("c14", role, f"the Types field shows both: {TWO['types']}", str(chips), [c.strip() for c in chips] == TWO["types"])
            w.step(page, "c14", side, role, user, "Both Types show (the fixed bug). Nothing is changed: Cancel.",
                   click=ed.get_by_role("button", name="Cancel"),
                   pins=[pin(ed.get_by_role("combobox", name="Stakeholder types").locator("xpath=../.."), f"{chips}", "info")])
            ed.wait_for(state="hidden")
        # c14 on the walk's company.
        if new and STATE.get("new_id"):
            edit_walk_company(page, mgr, side, role, user, new)
        else:
            w.status("c14", "not_walked", "the walk's company was not added (first setup failed)")
            w.status("c15", "not_walked", "the walk's company was not added (first setup failed)")


def edit_walk_company(page, mgr, side: str, role: str, user: str, new: str) -> None:
    mgr.get_by_role("textbox").first.fill(new)
    page.wait_for_timeout(1800)
    eb = mgr.locator(f'button[title="Edit {new}"]').first
    w.step(page, "c14", side, role, user, f"Edit the walk's company {new}.", click=eb)
    ed = page.get_by_test_id("tds-edit-stakeholder-dialog")
    ed.wait_for()
    page.wait_for_timeout(800)
    lf = ed.get_by_test_id("tds-stakeholder-logo-field")
    img = lf.locator("img")
    size = img.bounding_box() if img.count() else None
    w.check("c14", role, "the logo shows large, with Replace and Remove",
            f"img {size and (round(size['width']), round(size['height']))}; Replace {lf.get_by_role('button', name='Replace').count()}; "
            f"Remove {lf.get_by_role('button', name='Remove').count()}",
            bool(size) and lf.get_by_role("button", name="Replace").count() == 1 and lf.get_by_role("button", name="Remove").count() == 1)
    w.step(page, "c14", side, role, user, "The Logo field: the logo large, Replace and Remove. Remove.",
           click=lf.get_by_role("button", name="Remove"))
    page.wait_for_timeout(400)
    rm = lf.get_by_text("Logo removed").count()
    w.check("c14", role, "Remove shows \"Logo removed\" and Undo", f"removed {rm}; undo {lf.get_by_role('button', name='Undo').count()}",
            rm == 1 and lf.get_by_role("button", name="Undo").count() == 1)
    w.step(page, "c14", side, role, user, "\"Logo removed\", not saved yet. Undo.", click=lf.get_by_role("button", name="Undo"),
           pins=[pin(lf.get_by_text("Logo removed"), "Logo removed.", "info"),
                 pin(lf.get_by_text("Not saved yet", exact=False), "Not saved yet.", "info")])
    page.wait_for_timeout(400)
    back = lf.locator("img").count()
    w.check("c14", role, "Undo brings the logo back", f"{back} img", back == 1)
    newlogo = png(out / "files" / "zephyr-logo-v2.png", b"\x3b\xb0\x45")
    lf.locator('input[type="file"]').set_input_files(str(newlogo))
    page.wait_for_timeout(600)
    ns = lf.get_by_text("Not saved yet", exact=False).count()
    w.check("c14", role, "Replace with a file shows the new logo and \"Not saved yet\"",
            f"'New logo' {lf.get_by_text('New logo').count()}; not saved {ns}", ns == 1 and lf.get_by_text("New logo").count() == 1)
    renamed = f"{new} Renamed"
    ed.get_by_role("textbox", name="Stakeholder name").fill(renamed)
    tb = ed.get_by_role("combobox", name="Stakeholder types")
    rm_arch = ed.locator('[class*="multiValue"]').filter(has_text="Architect").locator('[role="button"], [class*="Remove"]').first
    rm_arch.click()
    tb.click()
    tb.fill("Consultant")
    page.keyboard.press("Enter")
    blur(page, "Edit TDS Stakeholder")
    page.wait_for_timeout(300)
    proj_before = db_json(a.after, "c14_project_before", SETTING_STATE, UNSET, json.dumps([STATE["new_id"]]))
    w.step(page, "c14", side, role, user, "A new logo (not saved yet), the name changed, Architect swapped for Consultant. Save.",
           click=ed.get_by_role("button", name="Save"),
           pins=[pin(lf, "New logo: not saved yet.", "info")])
    ed.wait_for(state="hidden", timeout=30_000)
    settle(page, 1500)
    after = db_json(a.after, "c14_after", SETTING_STATE, UNSET, json.dumps([STATE["new_id"]]))
    s0, s1 = proj_before["stk"][STATE["new_id"]], after["stk"][STATE["new_id"]]
    w.check("c14", "DB", f"saved: name \"{renamed}\", Types Client + Consultant, a new logo",
            str(s1 and {"name": s1["stakeholder_name"], "types": s1["types"], "logo": s1["logo"]}),
            bool(s1) and s1["stakeholder_name"] == renamed and s1["types"] == ["Client", "Consultant"] and s1["logo"] != s0["logo"])
    p0, p1 = proj_before["setting"] or {}, after["setting"] or {}
    w.check("c14", "DB", "the project set up with it keeps its old name and logo",
            f"{p0.get('client_name')} / {p0.get('client_logo')} -> {p1.get('client_name')} / {p1.get('client_logo')}",
            p0.get("client_name") == p1.get("client_name") == new and p0.get("client_logo") == p1.get("client_logo"))
    w.step(page, "c14", side, role, user, "Saved: the list shows the new name.",
           pins=[pin(mgr.locator("tbody tr").first, renamed, "info")])
    # c15: delete it.
    mgr.get_by_role("textbox").first.fill(renamed)
    page.wait_for_timeout(1800)
    db_ = mgr.locator(f'button[title="Delete {renamed}"]').first
    w.step(page, "c15", side, role, user, f"Delete {renamed} (made by this walk).", click=db_)
    dd = page.get_by_test_id("tds-delete-stakeholder-dialog")
    dd.wait_for()
    w.step(page, "c15", side, role, user, "It asks first, and says set-up projects keep their copy. Delete.",
           click=dd.get_by_role("button", name="Delete"))
    dd.wait_for(state="hidden", timeout=30_000)
    settle(page, 1500)
    gone = db_json(a.after, "c15_after", SETTING_STATE, UNSET, json.dumps([STATE["new_id"]]))
    files = gone["files"].get("client_logo", [])
    w.check("c15", "DB", "gone from the list", str(gone["stk"][STATE["new_id"]]), gone["stk"][STATE["new_id"]] is None)
    w.check("c15", "DB", "the project keeps its name and its logo copy (File still there)",
            f"{(gone['setting'] or {}).get('client_name')} / {files}",
            (gone["setting"] or {}).get("client_name") == new and bool(files))
    tot = table_total(page)
    w.check("c15", role, "the list finds it no more", str(tot), tot == 0)
    w.step(page, "c15", side, role, user, "Deleted: the search finds nothing.",
           pins=[pin(mgr.locator("tbody").first, f"{tot} rows.", "info")])


# ---------------------------------------------------------------- after: c16, c17


def seed_db() -> None:
    w.check("c16", "DB", "the seed patch is in the Patch Log", str(F["patch"]), F["patch"])
    w.check("c16", "DB", "companies seeded (count at the start of the run)", str(F["n_stk"]), F["n_stk"] > 0, "info")
    w.check("c16", "DB", "companies with two or more Types", str(F["n_two_plus"]), F["n_two_plus"] > 0)
    w.check("c16", "DB", "Nirmaan has a logo", str(NIR and NIR["logo"]), bool(NIR and NIR["logo"]))
    w.check("c16", "DB", "no company named only on TestCity-PROJ-00001",
            f"names only there: {F['only_test_names']}; in the list: {F['only_test_in_list']}", not F["only_test_in_list"])
    w.check("c16", "DB", "every company has at least one Types row", f"{F['n_no_types']} without", F["n_no_types"] == 0)
    w.check("c16", "DB", "companies with no logo (information)", str(F["no_logo"]), True, "info")


LOCAL_FILES = r'''
import json, sys
import frappe
since = sys.argv[1]
rows = frappe.get_all("File", filters={"creation": [">", since]}, fields=["name", "file_url", "attached_to_doctype"],
                      limit_page_length=0)
print("JSON " + json.dumps({"n": len(rows), "bucket": [r for r in rows if "frappe_gcp_attachment" in (r.file_url or "")]}))
'''


def files_local() -> None:
    """Every File the walk made (logo copies, uploads, datasheet copies) stayed on the env's disk."""
    res = db_json(a.after, "files_local", LOCAL_FILES, F["started"])
    w.check("c11", "DB", "every File made during the walk is local (no bucket URL)",
            f"{res['n']} Files made; {len(res['bucket'])} with a bucket URL", not res["bucket"])


def sizes(page, cid: str, side: str, role: str, user: str, what: str, checks) -> None:
    for wd in (390, 820):
        page.set_viewport_size({"width": wd, "height": 844 if wd == 390 else 1180})
        page.wait_for_timeout(900)
        sw, iw = no_hscroll(page)
        w.check(cid, role, f"{what} at {wd} px: no sideways page scroll", f"scrollWidth {sw}, width {iw}", sw <= iw)
        extra = checks(wd) if checks else []
        w.step(page, cid, side, role, user, f"{what} at {wd} px.", pins=extra)
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(600)


def after_sizes() -> None:
    side, role, user = "after", "Admin", a.admin
    with session(a.after, user, a.password) as (page, _):
        open_repo_tab(page)
        mgr = page.get_by_test_id("tds-stakeholders-manager")
        # The TDS Repository tab strip (fix 57bfca0e8: at 390 px the fourth label was cut off; it now scrolls sideways).
        tabs = ["TDS Items", "Repository Entries", "Items SKUs", "TDS Stakeholders"]
        last = page.get_by_role("button", name=tabs[-1], exact=True)
        strip = last.locator("xpath=..")

        def strip_checks(wd):
            n = sum(page.get_by_role("button", name=t, exact=True).count() for t in tabs)
            sw, cw = strip.evaluate("e => [e.scrollWidth, e.clientWidth]")
            strip.evaluate("e => { e.scrollLeft = e.scrollWidth; }")
            page.wait_for_timeout(300)
            sb, lb = strip.bounding_box(), last.bounding_box()
            inside = bool(sb and lb) and lb["x"] >= sb["x"] - 1 and lb["x"] + lb["width"] <= sb["x"] + sb["width"] + 1 \
                and lb["x"] + lb["width"] <= wd
            whole = last.evaluate("e => e.scrollWidth <= e.clientWidth")
            w.check("c17", role, f"tab strip at {wd} px: all four tabs", f"{n} of 4", n == 4)
            w.check("c17", role, f"tab strip at {wd} px: \"{tabs[-1]}\" readable after scrolling the strip "
                    f"(strip {sw} wide in {cw}{', scrolls' if sw > cw else ''})",
                    f"label box {lb and (round(lb['x']), round(lb['width']))} in strip {sb and (round(sb['x']), round(sb['width']))}; "
                    f"label whole {whole}", inside and whole)
            return [pin(last, f"\"{tabs[-1]}\" after scrolling the strip: {'whole' if inside and whole else 'cut'}.",
                        "info" if inside and whole else "nit")]
        sizes(page, "c17", side, role, user, "The TDS Repository tab strip, scrolled to its end", strip_checks)
        sizes(page, "c17", side, role, user, "The TDS Stakeholders tab",
              lambda wd: [pin(page.get_by_role("button", name="Add TDS Stakeholder"), "Add TDS Stakeholder.", "info")])
        eb = mgr.locator('button[title^="Edit "]').first
        eb.click()
        ed = page.get_by_test_id("tds-edit-stakeholder-dialog")
        ed.wait_for()

        def edit_checks(wd):
            save = ed.get_by_role("button", name="Save")
            bb = save.bounding_box()
            vh = page.viewport_size["height"]
            inside = ed.evaluate("e => [e.scrollHeight, e.clientHeight, getComputedStyle(e).overflowY]")
            vis = bool(bb) and bb["y"] + bb["height"] <= vh
            if not vis:
                ed.evaluate("e => e.scrollTop = e.scrollHeight")
                page.wait_for_timeout(300)
                bb2 = save.bounding_box()
                vis = bool(bb2) and bb2["y"] + bb2["height"] <= vh
            w.check("c17", role, f"edit dialog at {wd} px: Save reachable inside the dialog (scrolls inside: {inside})",
                    f"Save box {bb}", vis)
            return [pin(save, "Save.", "info" if vis else "must")]
        sizes(page, "c17", side, role, user, "The edit dialog", edit_checks)
        ed.get_by_role("button", name="Cancel").click()
        ed.wait_for(state="hidden")
        # Setup dialog.
        open_tds(page, C5["target"])
        page.get_by_role("button", name="Edit Details").click()
        dlg = setup_dialog(page)
        page.wait_for_timeout(800)

        def setup_checks(wd):
            t = dlg.get_by_text("Set up TDS Repository", exact=True).bounding_box()
            b = dlg.get_by_role("button", name="Add TDS Stakeholder").bounding_box()
            c1 = page.get_by_test_id("tds-setup-box-Client").bounding_box()
            c2 = page.get_by_test_id("tds-setup-box-Project Manager").bounding_box()
            cols = 1 if c2["y"] > c1["y"] + 5 else 2
            want = 1 if wd == 390 else 2
            w.check("c17", role, f"setup dialog at {wd} px: boxes in {want} column(s)", f"{cols}", cols == want)
            if wd == 390:
                w.check("c17", role, "at 390 px the title sits above Add TDS Stakeholder", f"title y {t and t['y']}, button y {b and b['y']}",
                        bool(t and b) and b["y"] >= t["y"] + t["height"] - 2)
            return [pin(dlg.get_by_role("button", name="Add TDS Stakeholder"), "Add TDS Stakeholder.", "info")]
        sizes(page, "c17", side, role, user, "The TDS setup dialog", setup_checks)
        dlg.get_by_role("button", name="Cancel").click()
        dlg.wait_for(state="hidden")
        idlg = open_import(page)
        pick_source(page, idlg, C5["source"])

        def import_checks(wd):
            s = idlg.get_by_role("textbox", name="Search source rows").bounding_box()
            f_ = idlg.get_by_role("combobox", name="Work Package filter").bounding_box()
            box = idlg.locator("table").locator("xpath=..")
            sw = box.evaluate("e => [e.scrollWidth, e.clientWidth]")
            if wd == 390:
                w.check("c17", role, "import dialog at 390 px: filters stacked", f"search y {s and s['y']}, filter y {f_ and f_['y']}",
                        bool(s and f_) and f_["y"] > s["y"] + 5)
                w.check("c17", role, "import dialog at 390 px: the table scrolls sideways inside", str(sw), sw[0] > sw[1])
            return [pin(idlg.get_by_role("textbox", name="Search source rows"), "Search.", "info")]
        sizes(page, "c17", side, role, user, "The Import dialog", import_checks)
        idlg.get_by_role("button", name="Cancel").click()


# ---------------------------------------------------------------- run


def guarded(cid: str, fn) -> None:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        w.status(cid, "failed", f"walk stopped in {fn.__name__}: {type(e).__name__}: {str(e).splitlines()[0][:200]}")
        w.data.setdefault("stops", []).append({"fn": fn.__name__, "error": f"{type(e).__name__}: {str(e)[:600]}"})


if not F["c7"]:
    w.status("c7", "not_walked", "the data has no importable row whose item + make is Rejected (by Admin) on the target: "
             "every Rejected row in the env is an old ITEM-/CUS- row")

w.check("c3", "DB", "the walk's users see its records",
        f"PM rows {F['pm_sees']}; PMO rows {F['pmo_sees']}; PMO stakeholders {F['pmo_sees_stk']}",
        all(F["pm_sees"].values()) and all(F["pmo_sees"].values()), "info")

PLAN = [("c1", before_pm), ("c13", before_admin), ("c1", after_pm), ("c3", after_pmo), ("c11", after_admin),
        ("c16", seed_db), ("c17", after_sizes), ("c11", files_local)]
for cid, fn in PLAN:
    if not a.only or fn.__name__ in a.only:
        guarded(cid, fn)

for c in w.data["changes"]:
    if c["status"] in ("failed", "not_walked") and c["reason"]:
        continue
    if not any(x["change"] == c["id"] for x in w.data["steps"] + w.data["checks"]):
        continue
    bad = [k for k in w.data["checks"] if k["change"] == c["id"] and not k["ok"] and k["kind"] == "must"]
    musts = [p for s in w.data["steps"] if s["change"] == c["id"] for p in s["pins"] if p["kind"] == "must"]
    w.status(c["id"], "failed" if bad or musts else "seen",
             "; ".join(f"{k['role']}: expected {k['expect']}, saw {k['seen']}" for k in bad))
(out / "state.json").write_text(json.dumps(STATE, indent=1, default=str))
print(w.save())
