"""Walk branch feat/audit-view-merged (Reports > Audit View: one merged table with a Report Type column, no Report Type
select, new Invoices columns, filters that follow each other, summary cards that follow the filters) on its env and on
an env of develop, before vs after. The branch has no PR: its claims (c1-c11) are its six commit messages.

    python3 .claude/skills/pr-walk/bin/walk_branch_audit_view_merged.py <out dir> setup  --after <env> --before <env>
    python3 .claude/skills/pr-walk/bin/walk_branch_audit_view_merged.py <out dir> before --after <env> --before <env>
    python3 .claude/skills/pr-walk/bin/walk_branch_audit_view_merged.py <out dir> after  --after <env> --before <env>
    python3 .claude/skills/pr-walk/bin/walk_branch_audit_view_merged.py <out dir> finish --after <env> --before <env>

Run from the checkout root with both envs served (`devenv.sh serve <env> --wait`), with plain python3 where
Playwright sits in the user's site-packages. `setup` reads every expected count, sum and sample row from each env's
DB with its own SQL (not through the report's API), picks one unlocked user per role from the role profile, and sets
the walk's password for them on both envs. `before` runs first (it keeps the develop screen's tab counts in
state.json for the after side's sums), then `after`, then `finish` rolls each claim up. Optional function names after
the mode run only those. The walk writes nothing to the DB but the users' test password.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[1] / "verify" / "bin"))
sys.path.insert(0, str(HERE))

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("mode", choices=["setup", "before", "after", "finish"])
ap.add_argument("only", nargs="*")
ap.add_argument("--after", required=True)
ap.add_argument("--before", required=True)
ap.add_argument("--password", default="WalkPw-AuditMerged")
ap.add_argument("--data-note", default="")
a = ap.parse_args()
out = Path(a.out).expanduser()
out.mkdir(parents=True, exist_ok=True)
import os  # noqa: E402

os.environ["VERIFY_OUT"] = str(out / "drive")

from drive import base_url, session  # noqa: E402
from feature_walk import PRELUDE, is_locked, sidebar_ready  # noqa: E402
from record import Walk, pin  # noqa: E402

DEVENV = str(ROOT / "scripts/devenv/devenv.sh")
ENVS = {"after": a.after, "before": a.before}
PW = a.password
PRESET, FROM, TO = "FY 26-27", "2026-04-01", "2027-03-31"
PROFILES = {"Admin": "Nirmaan Admin Profile", "Accountant": "Nirmaan Accountant Profile",
            "Accountant Lead": "Nirmaan Accountant Lead Profile",
            "Procurement Executive": "Nirmaan Procurement Executive Profile",
            "PMO Executive": "Nirmaan PMO Executive Profile"}
INVOICE_COLUMNS = ["Report Type", "Type", "Against", "Invoice No.", "Project", "Vendor", "Vendor GST", "Vendor PAN",
                   "Nirmaan Billing GST", "Invoice date", "Created On", "Invoiced excl GST", "GST Amount",
                   "Invoice incl GST"]

STATE = out / "state.json"
state: dict = json.loads(STATE.read_text()) if STATE.exists() else {}


def keep() -> None:
    STATE.write_text(json.dumps(state, indent=1, default=str))


w = Walk(out, pr={"number": "feat/audit-view-merged",
                  "title": "Audit View: one merged table, a Report Type column, new invoice columns",
                  "url": "", "author": "", "head": "c57aff273", "base": "f5a1a3081"},
         envs=ENVS, data_note=a.data_note)
if (out / "walk.json").exists():
    old = json.loads((out / "walk.json").read_text())
    w.data["steps"], w.data["checks"] = old["steps"], old["checks"]
    w.data["errors"] = old.get("errors", [])
    w.data["data_note"] = w.data["data_note"] or old.get("data_note", "")

w.change("c1", "1 · No Report Type select on Audit View",
         "Before: a Report Type select beside the report tabs offers Projects Data / Non Projects Data. After: no select "
         "on Audit View; other report tabs keep theirs (Projects). A saved link with report=Non Project View or "
         "report=All Project View opens the page normally.")
w.change("c2", "2 · Invoices is one table",
         "PO, WO, Project Expense and Non-Project Expense rows together; the first column is Report Type (Project data "
         "/ Non Project data) with a filter. For FY 26-27 the after Invoices count = before's Projects Data Invoices + "
         "before's Non Projects Data Invoices.")
w.change("c3", "3 · Payments is one table",
         "The same for Payments; its UTR column reads \"UTR / Ref\" for every row; the count is the sum of the two "
         "old views.")
w.change("c4", "4 · Orders is unchanged",
         "Orders is PO + WO only, the same count before and after, with no Report Type column.")
w.change("c5", "5 · New Invoices columns",
         "Report Type · Type · Against · Invoice No. · Project · Vendor · Vendor GST · Vendor PAN · Nirmaan Billing GST · "
         "Invoice date · Created On · Invoiced excl GST · GST Amount · Invoice incl GST. A typed split shows its excl "
         "GST and GST; an old invoice with both 0 shows \"—\"; Vendor GST / PAN from the Vendors record; Billing GST by "
         "the order's Project GST, else its project's, else Bengaluru (a Non-Project Expense always Bengaluru); "
         "Created On = the record's creation day.")
w.change("c6", "6 · Filters follow each other",
         "Vendor GST, Vendor PAN and Nirmaan Billing GST have filters with a \"(blank)\" choice. Each filter lists only "
         "the values the other filters and the search leave; a ticked value no row holds any more stays as \"(0)\".")
w.change("c7", "7 · Summary cards follow the filters and search",
         "With a filter on, the Invoice incl GST card's figure and count equal the rows the table shows; the tab counts "
         "stay whole-range. The context line shows \"Filters:\" and one badge per filter and the search, gone when "
         "cleared. No \"Project data + Non Project data\" label on Invoices / Payments; \"PO + WO\" on Orders.")
w.change("c8", "8 · Project / Non Project line on the cards",
         "The Invoice incl GST card (renamed from Invoice amount) and the Net paid card end with \"Project data ₹… (n) · "
         "Non Project data ₹… (n)\", adding up to the card's figure and count.")
w.change("c9", "9 · Layout at 1440 and 1280",
         "No header or cell runs into the next column on any tab; Project and Vendor show whole names (no \"…\"); the "
         "Invoices table scrolls sideways inside its box, not the page.")
w.change("c10", "10 · Export",
         "On Invoices with a filter on, Export downloads a CSV with the table's filtered row count and the c5 headers in "
         "that order; an old invoice's excl GST / GST cells are empty.")
w.change("c11", "11 · Roles unchanged",
         "Accountant and Accountant Lead see Audit View with the merged table; Procurement Executive and PMO Executive "
         "do not see the Audit View tab, before and after alike.")


# ---------------------------------------------------------------- DB
def db(env: str, name: str, code: str, *args: str):
    """Run `code` on the env DB (PRELUDE first); it must emit() one JSON line. Script and output kept under db/."""
    src = out / "db" / f"walk_branch_audit_view_merged.{env}.{name}.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(PRELUDE + code)
    res = subprocess.run([DEVENV, "script", env, str(src), *args], capture_output=True, text=True, timeout=900)
    src.with_suffix(".txt").write_text(res.stdout + res.stderr)
    line = next((ln for ln in res.stdout.splitlines() if ln.startswith("JSON ")), None)
    if line is None:
        raise RuntimeError(f"db {name} on {env}: no JSON line; see {src.with_suffix('.txt')}")
    return json.loads(line[5:])


FACTS = r'''
from nirmaan_stack.services import payment_tds
F, T = sys.argv[1], sys.argv[2]
FC, TC = F + " 00:00:00", T + " 23:59:59.999999"
q = lambda s, *a: frappe.db.sql(s, a, as_dict=True)
one = lambda s, *a: frappe.db.sql(s, a)[0][0]
ORD = ("Procurement Orders", "Service Requests")
VI_W = """vi.status='Approved' and vi.document_type in ('Procurement Orders','Service Requests')
          and vi.invoice_date between %s and %s"""
EXP_W = "status='Paid' and invoice_date between %s and %s and trim(coalesce(invoice_ref,''))!=''"

gst_names = {r.name: (r.gst_name or "").strip() for r in q('select name, gst_name from "tabProject GST"')}
blr = [k for k, v in gst_names.items() if v == "Bengaluru"]
DEFAULT = blr[0] if blr else None

def billing(against, own, proj):
    if against == "Non-Project Expense":
        g = DEFAULT
    else:
        g = (own or "").strip() or (proj or "").strip() or DEFAULT
    return gst_names.get(g) or g

counts = {
  "inv_vi": one(f'select count(*) from "tabVendor Invoices" vi where {VI_W}', F, T),
  "inv_po": one(f'select count(*) from "tabVendor Invoices" vi where {VI_W} and vi.document_type=%s', F, T, ORD[0]),
  "inv_wo": one(f'select count(*) from "tabVendor Invoices" vi where {VI_W} and vi.document_type=%s', F, T, ORD[1]),
  "inv_pe": one(f'select count(*) from "tabProject Expenses" where {EXP_W}', F, T),
  "inv_npe": one(f'select count(*) from "tabNon Project Expenses" where {EXP_W}', F, T),
  "pay_pp": one("""select count(*) from "tabProject Payments" where status='Paid'
       and document_type in ('Procurement Orders','Service Requests') and payment_date between %s and %s""", F, T),
  "pay_pe": one("""select count(*) from "tabProject Expenses" where status='Paid' and payment_date between %s and %s""", F, T),
  "pay_npe": one("""select count(*) from "tabNon Project Expenses" where status='Paid' and payment_date between %s and %s""", F, T),
  "ord_po": one("""select count(*) from "tabProcurement Orders" where status not in ('Inactive','Cancelled','Merged')
       and creation between %s and %s""", FC, TC),
  "ord_wo": one("""select count(*) from "tabService Requests" where status='Approved' and creation between %s and %s""", FC, TC),
}
sums = {
  "inv_project": float(one(f'select coalesce(sum(vi.invoice_amount),0) from "tabVendor Invoices" vi where {VI_W}', F, T))
               + float(one(f'select coalesce(sum(amount),0) from "tabProject Expenses" where {EXP_W}', F, T)),
  "inv_nonproject": float(one(f'select coalesce(sum(amount),0) from "tabNon Project Expenses" where {EXP_W}', F, T)),
}
pp_amount = float(one("""select coalesce(sum(amount),0) from "tabProject Payments" where status='Paid'
    and document_type in ('Procurement Orders','Service Requests') and payment_date between %s and %s""", F, T))
pp_tds = float(one(f"""select coalesce(sum(coalesce(t.vendor_borne_tds,0)+coalesce(t.company_borne_tds,0)),0)
    from ({payment_tds.paid_borne_tds_sql()}) t join "tabProject Payments" pp on pp.name=t.project_payment
    where pp.status='Paid' and pp.document_type in ('Procurement Orders','Service Requests')
    and pp.payment_date between %s and %s""", F, T))
sums["pay_project"] = pp_amount + pp_tds + float(one("""select coalesce(sum(amount),0) from "tabProject Expenses"
    where status='Paid' and payment_date between %s and %s""", F, T))
sums["pay_nonproject"] = float(one("""select coalesce(sum(amount),0) from "tabNon Project Expenses"
    where status='Paid' and payment_date between %s and %s""", F, T))

# Invoice numbers that appear once in the FY's invoice rows (so a search finds one row), at least 8 characters.
UNIQ = f"""with inv as (
    select trim(vi.invoice_no) no from "tabVendor Invoices" vi where {VI_W}
    union all select trim(invoice_ref) from "tabProject Expenses" where {EXP_W}
    union all select trim(invoice_ref) from "tabNon Project Expenses" where {EXP_W}),
  uniq as (select no from inv group by no having count(*) = 1 and length(no) >= 8)"""
VI_ROW = UNIQ + """
select vi.name, vi.document_type, vi.document_name, trim(vi.invoice_no) invoice_no, vi.vendor, v.vendor_name,
       v.vendor_gst, v.vendor_pan, vi.invoice_date, vi.creation::date created_on, vi.invoice_amount,
       vi.invoice_base_amount, vi.invoice_gst_amount, coalesce(po.project_gst, sr.project_gst) own_gst,
       p.project_gst proj_gst, p.project_name
from "tabVendor Invoices" vi join uniq on uniq.no = trim(vi.invoice_no)
left join "tabVendors" v on v.name = vi.vendor
left join "tabProcurement Orders" po on vi.document_type='Procurement Orders' and po.name = vi.document_name
left join "tabService Requests" sr on vi.document_type='Service Requests' and sr.name = vi.document_name
left join "tabProjects" p on p.name = vi.project
where """ + VI_W + """ and {cond}
order by vi.invoice_date desc, vi.name limit 1"""

def vi_sample(cond, why):
    rows = q(VI_ROW.replace("{cond}", cond), F, T, F, T, F, T, F, T)
    if not rows:
        return {"why": why, "missing": True}
    r = rows[0]
    against = "PO" if r.document_type == ORD[0] else "WO"
    typed = bool(float(r.invoice_base_amount or 0) or float(r.invoice_gst_amount or 0))
    return {"why": why, "report_type": "Project data", "type": against, "against": r.document_name,
            "invoice_no": r.invoice_no, "vendor": r.vendor, "vendor_name": r.vendor_name,
            "vendor_gst": (r.vendor_gst or "").strip() or None, "vendor_pan": (r.vendor_pan or "").strip() or None,
            "billing": billing(against, r.own_gst, r.proj_gst),
            "billing_from": "the order's own" if (r.own_gst or "").strip() else ("the project's" if (r.proj_gst or "").strip() else "neither: Bengaluru"),
            "invoice_date": str(r.invoice_date), "created_on": str(r.created_on), "incl": float(r.invoice_amount or 0),
            "excl": float(r.invoice_base_amount or 0) if typed else None,
            "gst": float(r.invoice_gst_amount or 0) if typed else None, "project_name": r.project_name}

def exp_sample(doctype, against, why):
    proj = ', e.projects, p.project_gst proj_gst, p.project_name' if doctype == "Project Expenses" else ''
    join = 'left join "tabProjects" p on p.name = e.projects' if doctype == "Project Expenses" else ''
    rows = q(f"""{UNIQ} select e.name, trim(e.invoice_ref) invoice_no, e.invoice_date, e.creation::date created_on,
        e.amount {proj} from "tab{doctype}" e join uniq on uniq.no = trim(e.invoice_ref) {join}
        where e.status='Paid' and e.invoice_date between %s and %s order by e.invoice_date desc, e.name limit 1""",
        F, T, F, T, F, T, F, T)
    if not rows:
        return {"why": why, "missing": True}
    r = rows[0]
    return {"why": why, "report_type": "Non Project data" if against == "Non-Project Expense" else "Project data",
            "type": against, "id": r.name, "invoice_no": r.invoice_no, "vendor_gst": None, "vendor_pan": None,
            "billing": billing(against, None, r.get("proj_gst")),
            "invoice_date": str(r.invoice_date), "created_on": str(r.created_on), "incl": float(r.amount or 0),
            "excl": None, "gst": None, "project_name": r.get("project_name")}

TYPED = "(coalesce(vi.invoice_base_amount,0)!=0 or coalesce(vi.invoice_gst_amount,0)!=0)"
OLD = "(coalesce(vi.invoice_base_amount,0)=0 and coalesce(vi.invoice_gst_amount,0)=0)"
samples = {
  "typed_po": vi_sample(f"vi.document_type='Procurement Orders' and {TYPED} and coalesce(v.vendor_gst,'')!='' "
                        "and coalesce(po.project_gst,'') not in ('', '" + (DEFAULT or '') + "')",
                        "a PO invoice with a typed split, billed to its PO's own non-Bengaluru Project GST"),
  "old_po": vi_sample(f"vi.document_type='Procurement Orders' and {OLD}", "an old PO invoice, excl GST and GST left at 0"),
  "wo": vi_sample("vi.document_type='Service Requests'", "a WO invoice"),
  "proj_gst": vi_sample("coalesce(po.project_gst, sr.project_gst, '')='' and coalesce(p.project_gst,'')!=''",
                        "a PO / WO with no Project GST of its own: its project's"),
  "no_gst": vi_sample("coalesce(po.project_gst, sr.project_gst, '')='' and coalesce(p.project_gst,'')=''",
                      "a PO / WO with no Project GST and a project with none: Bengaluru"),
  "pe": exp_sample("Project Expenses", "Project Expense", "a Project Expense: its project's GST, else Bengaluru"),
  "npe": exp_sample("Non Project Expenses", "Non-Project Expense", "a Non-Project Expense: always Bengaluru"),
}
chain = q(f"""select count(*) filter (where coalesce(po.project_gst, sr.project_gst,'')!='') own,
    count(*) filter (where coalesce(po.project_gst, sr.project_gst,'')='' and coalesce(p.project_gst,'')!='') proj,
    count(*) filter (where coalesce(po.project_gst, sr.project_gst,'')='' and coalesce(p.project_gst,'')='') neither
    from "tabVendor Invoices" vi
    left join "tabProcurement Orders" po on vi.document_type='Procurement Orders' and po.name = vi.document_name
    left join "tabService Requests" sr on vi.document_type='Service Requests' and sr.name = vi.document_name
    left join "tabProjects" p on p.name = vi.project where {VI_W}""", F, T)[0]

# The vendor for the filter, card and export claims: one name held by one vendor, with an old and a typed invoice in
# the FY, and 4-40 invoices in all.
vend = q(f"""select vi.vendor, v.vendor_name, count(*) n,
        count(*) filter (where {OLD}) old_n, count(*) filter (where {TYPED}) typed_n
    from "tabVendor Invoices" vi join "tabVendors" v on v.name = vi.vendor where {VI_W}
    and (select count(*) from "tabVendors" v2 where v2.vendor_name = v.vendor_name) = 1
    group by vi.vendor, v.vendor_name having count(*) filter (where {OLD}) >= 1 and count(*) filter (where {TYPED}) >= 1
       and count(*) between 4 and 40
    order by count(*) desc, vi.vendor limit 1""", F, T)
vendor = None
if vend:
    vv = vend[0]
    pe_n = one(f'select count(*) from "tabProject Expenses" where {EXP_W} and vendor=%s', F, T, vv.vendor)
    pe_s = float(one(f'select coalesce(sum(amount),0) from "tabProject Expenses" where {EXP_W} and vendor=%s', F, T, vv.vendor))
    vi_s = float(one(f'select coalesce(sum(vi.invoice_amount),0) from "tabVendor Invoices" vi where {VI_W} and vi.vendor=%s', F, T, vv.vendor))
    old_no = q(f"""select trim(vi.invoice_no) no from "tabVendor Invoices" vi where {VI_W} and vi.vendor=%s and {OLD}
        order by vi.invoice_date, vi.name""", F, T, vv.vendor)
    vendor = {"id": vv.vendor, "name": vv.vendor_name, "count": int(vv.n) + int(pe_n), "sum": vi_s + pe_s,
              "old_invoice_nos": [r.no for r in old_no]}

emit({"counts": counts, "sums": sums, "samples": samples, "chain": chain, "vendor": vendor,
      "users": {r: candidates(p) for r, p in json.loads(sys.argv[3]).items()}})
'''


def setup() -> None:
    for side, env in ENVS.items():
        state[env] = db(env, "facts", FACTS, FROM, TO, json.dumps(PROFILES))
        keep()
        print(env, json.dumps({k: v for k, v in state[env].items() if k != "users"}, default=str)[:3000])
    # One user per role: the first candidate (on the after env's list) the app does not lock on either env.
    users = {}
    for role in PROFILES:
        for email in state[a.after]["users"][role]:
            for env in ENVS.values():
                subprocess.run([DEVENV, "run", env, "set-password", email, PW], capture_output=True, text=True,
                               timeout=300, check=True)
            locked = False
            for env in ENVS.values():
                with session(env, email, PW) as (page, _):
                    locked = locked or is_locked(page)
            if not locked:
                users[role] = email
                break
        else:
            raise SystemExit(f"no unlocked {role} user")
    state["users"] = users
    keep()
    print(json.dumps(users))


# ---------------------------------------------------------------- screen helpers
def settle(page, ms: int = 1500) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def num(s: str) -> float | None:
    m = re.search(r"-?[\d,]+(?:\.\d+)?", s.replace("₹", ""))
    return float(m.group(0).replace(",", "")) if m else None


def compact(s: str) -> float | None:
    """'₹10.85 Cr' / '₹90.74 L' / '₹2,419' to rupees."""
    m = re.search(r"(-?)₹([\d,.]+)\s*(Cr|L)?", s)
    if not m:
        return None
    v = float(m.group(2).replace(",", "")) * {"Cr": 1e7, "L": 1e5, None: 1}[m.group(3)]
    return -v if m.group(1) else v


def compact_tol(v: float) -> float:
    """Half a unit of the compact figure's last digit."""
    a = abs(v)
    return 0.005 * 1e7 if a >= 1e7 else (0.005 * 1e5 if a >= 1e5 else 0.5)


def ddmmmyyyy(iso: str) -> str:
    import datetime
    return datetime.date.fromisoformat(iso[:10]).strftime("%d-%b-%Y")


def menu(page):
    return page.locator('[data-sidebar="menu-button"]')


def date_box(page):
    return page.locator("button").filter(has_text=re.compile(r"^(Pick a date range|ALL|FY \d\d-\d\d|.*\d{4}.*)$")).first


def tab(page, name: str):
    return page.get_by_role("tab", name=re.compile(rf"^{name}")).first


def tab_counts(page) -> dict:
    counts = {}
    for t in page.get_by_role("tab").all_inner_texts():
        m = re.match(r"\s*(Orders|Invoices|Payments)\s+([\d,]+)\s*$", t.replace("\n", " "))
        if m:
            counts[m.group(1).lower()] = int(m.group(2).replace(",", ""))
    return counts


def heads(page) -> list[str]:
    return [h.strip() for h in page.locator("thead th").all_inner_texts()]


def head(page, name: str):
    return page.locator("thead th").filter(has_text=re.compile(rf"^\s*{re.escape(name)}\s*$")).first


def funnel(page, name: str):
    """A column's filter trigger: the clickable div around its funnel icon."""
    return head(page, name).locator("div.cursor-pointer").first


def options(page) -> list[str]:
    return [o.strip() for o in page.locator("[cmdk-item]").all_inner_texts()]


def option(page, label_start: str):
    return page.locator("[cmdk-item]").filter(has_text=re.compile(rf"^{re.escape(label_start)} \(\d+\)$")).first


def table_total(page) -> int | None:
    m = re.search(r"Page \d+ of \d+ \(\d+-\d+ of (\d+)\)", page.locator("body").inner_text())
    return int(m.group(1)) if m else None


def search_box(page):
    return page.get_by_placeholder(re.compile(r"^Search by", re.I)).first


def context_line(page):
    return page.locator('[role="tabpanel"] > div').first


ROWS = """() => { const hs = [...document.querySelectorAll('thead th')].map(th => th.innerText.trim());
  return [...document.querySelectorAll('tbody tr')].map(tr => { const o = {};
    [...tr.querySelectorAll('td')].forEach((td, i) => o[hs[i]] = td.innerText.trim()); return o; }); }"""


def summary_card(page, label: str):
    grp = page.get_by_role("group", name=re.compile(r"summary$"))
    return grp.locator(":scope > div").filter(has_text=re.compile(label, re.I)).first


def read_card(page, label: str, unit: str) -> dict:
    card = summary_card(page, label)
    t = card.inner_text()
    flat = " ".join(t.split())
    fig = re.search(r"NET PAID\s*(₹[\d,]+)", flat, re.I) if unit == "payments" else \
        re.search(r"INVOICE INCL GST\s*(₹[\d,]+)", flat, re.I)
    cnt = re.search(rf"([\d,]+) {unit}", flat)
    split = {}
    for k in ("Project data", "Non Project data"):
        m = re.search(rf"(?<!Non ){k}\s*(-?₹[\d,.]+(?:\s*(?:Cr|L))?)\s*\(([\d,]+)\)", flat)
        if m:
            split[k] = {"text": m.group(1), "value": compact(m.group(1)), "count": int(m.group(2).replace(",", ""))}
    return {"text": flat, "figure": num(fig.group(1)) if fig else None, "count": int(cnt.group(1).replace(",", "")) if cnt else None,
            "split": split}


def open_audit(page, side: str, role: str, user: str, cid: str, record: bool = True) -> None:
    """Sidebar Reports -> Audit View -> the date box -> FY 26-27 -> Escape."""
    sidebar_ready(page)
    rep = menu(page).get_by_text("Reports", exact=True)
    av = page.get_by_role("button", name="Audit View", exact=True)
    if record:
        w.step(page, cid, side, role, user, "Open Reports from the sidebar.", click=rep)
        settle(page, 2500)
        w.step(page, cid, side, role, user, "Open the Audit View report tab.", click=av)
        settle(page, 2500)
        w.step(page, cid, side, role, user, f"Step 1: open the date box and pick {PRESET}, then Escape.",
               click=date_box(page))
    else:
        rep.click()
        settle(page, 2500)
        av.click()
        settle(page, 2500)
        date_box(page).click()
    settle(page, 600)
    page.get_by_role("button", name=PRESET, exact=True).click()
    settle(page, 800)
    page.keyboard.press("Escape")
    settle(page, 3000)


def with_user(role: str):
    return state["users"][role]


def facts(side: str) -> dict:
    return state[ENVS[side]]


# ---------------------------------------------------------------- c1 c2 c3 c4: the select and the counts
def select_and_counts(side: str) -> None:
    env, f = ENVS[side], facts(side)
    c = f["counts"]
    role, user = "Admin", with_user("Admin")
    with session(env, user, PW) as (page, _):
        sidebar_ready(page)
        w.step(page, "c1", side, role, user, "Open Reports from the sidebar.", click=menu(page).get_by_text("Reports", exact=True))
        settle(page, 2500)
        proj_sel = page.locator("main").get_by_role("combobox").first
        ptxt = proj_sel.inner_text().strip() if proj_sel.count() else ""
        w.check("c1", role, "the Projects report tab keeps its own report select" if side == "after" else
                "(before) the Projects report tab's select", ptxt or "none", bool(ptxt),
                kind="must" if side == "after" else "info")
        w.step(page, "c1", side, role, user, f"Reports opens on Projects; its report select reads \"{ptxt}\". Open "
               "Audit View.", click=page.get_by_role("button", name="Audit View", exact=True),
               pins=[pin(proj_sel, f"Projects keeps its select: \"{ptxt}\".", "info")] if ptxt else [])
        settle(page, 2500)
        sel = page.locator("main").get_by_role("combobox")
        n_sel = sel.count()
        if side == "before":
            stxt = sel.first.inner_text().strip() if n_sel else ""
            w.check("c1", role, "(before) Audit View has a Report Type select", stxt or "none", True, kind="info")
            w.step(page, "c1", side, role, user, f"Audit View on develop: a Report Type select reading \"{stxt}\". "
                   "Open it.", click=sel.first)
            settle(page, 800)
            opts = [o.strip() for o in page.get_by_role("option").all_inner_texts()]
            state.setdefault("before_select", opts)
            keep()
            w.step(page, "c1", side, role, user, f"It offers {' / '.join(opts)}. Escape.",
                   pins=[pin(page.get_by_role("listbox").first, f"Options: {', '.join(opts)}.", "info")])
            page.keyboard.press("Escape")
            settle(page, 600)
        else:
            w.check("c1", role, "no select on the Audit View tab", f"{n_sel} select(s) in the page body", n_sel == 0)
            w.step(page, "c1", side, role, user, "Audit View on the branch: no Report Type select beside the report "
                   "tabs, straight to Step 1.",
                   pins=[pin(page.get_by_role("button", name="Audit View", exact=True),
                             "No select here any more." if n_sel == 0 else f"{n_sel} select(s) still on the page.",
                             "info" if n_sel == 0 else "must")])
        w.step(page, "c2", side, role, user, f"Step 1: open the date box and pick {PRESET}, then Escape.", click=date_box(page))
        settle(page, 600)
        page.get_by_role("button", name=PRESET, exact=True).click()
        settle(page, 800)
        page.keyboard.press("Escape")
        settle(page, 3500)
        tc = tab_counts(page)
        key = "Projects Data" if side == "before" else "merged"
        state.setdefault("tabs", {})[f"{side}-{key}"] = tc
        keep()
        db_proj_inv, db_npe_inv = c["inv_vi"] + c["inv_pe"], c["inv_npe"]
        db_proj_pay, db_npe_pay = c["pay_pp"] + c["pay_pe"], c["pay_npe"]
        db_ord = c["ord_po"] + c["ord_wo"]
        if side == "before":
            w.check("c2", role, f"(before) Projects Data Invoices = DB PO/WO invoices + Project Expense invoices ({db_proj_inv})",
                    str(tc.get("invoices")), tc.get("invoices") == db_proj_inv, kind="info")
            w.check("c3", role, f"(before) Projects Data Payments = DB ({db_proj_pay})", str(tc.get("payments")),
                    tc.get("payments") == db_proj_pay, kind="info")
            w.check("c4", role, f"(before) Orders = DB live POs + Approved WOs ({db_ord})", str(tc.get("orders")),
                    tc.get("orders") == db_ord, kind="info")
            w.step(page, "c2", side, role, user, f"{PRESET}, Projects Data: Orders {tc.get('orders')}, Invoices "
                   f"{tc.get('invoices')}, Payments {tc.get('payments')}. Switch Report Type to Non Projects Data.",
                   click=page.locator("main").get_by_role("combobox").first,
                   pins=[pin(tab(page, "Invoices"), f"Projects Data Invoices: {tc.get('invoices')} (DB {db_proj_inv}).", "info"),
                         pin(tab(page, "Payments"), f"Projects Data Payments: {tc.get('payments')} (DB {db_proj_pay}).", "info")])
            page.get_by_role("option", name="Non Projects Data", exact=True).click()
            settle(page, 2000)
            if date_box(page).inner_text().strip() != PRESET:
                date_box(page).click()
                settle(page, 600)
                page.get_by_role("button", name=PRESET, exact=True).click()
                settle(page, 800)
                page.keyboard.press("Escape")
                settle(page, 3500)
            tn = tab_counts(page)
            state["tabs"]["before-Non Projects Data"] = tn
            keep()
            w.check("c2", role, f"(before) Non Projects Data Invoices = DB Non-Project Expense invoices ({db_npe_inv})",
                    str(tn.get("invoices")), tn.get("invoices") == db_npe_inv, kind="info")
            w.check("c3", role, f"(before) Non Projects Data Payments = DB ({db_npe_pay})", str(tn.get("payments")),
                    tn.get("payments") == db_npe_pay, kind="info")
            w.step(page, "c2", side, role, user, f"{PRESET}, Non Projects Data: Invoices {tn.get('invoices')}, Payments "
                   f"{tn.get('payments')} (no Orders tab).",
                   pins=[pin(tab(page, "Invoices"), f"Non Projects Data Invoices: {tn.get('invoices')} (DB {db_npe_inv}).", "info"),
                         pin(tab(page, "Payments"), f"Non Projects Data Payments: {tn.get('payments')} (DB {db_npe_pay}).", "info")])
            return
        # after: the merged counts against the DB and against develop's two views on screen.
        bp, bn = state.get("tabs", {}).get("before-Projects Data", {}), state.get("tabs", {}).get("before-Non Projects Data", {})
        for t, cid, dbn, unit in (("invoices", "c2", db_proj_inv + db_npe_inv, "Invoices"),
                                  ("payments", "c3", db_proj_pay + db_npe_pay, "Payments")):
            w.check(cid, role, f"{unit} count = DB, project + non-project ({dbn})", str(tc.get(t)), tc.get(t) == dbn)
            sb = (bp.get(t) or 0) + (bn.get(t) or 0) if bp and bn else None
            w.check(cid, role, f"{unit} count = before's Projects Data + Non Projects Data on screen "
                    f"({bp.get(t)} + {bn.get(t)} = {sb})", str(tc.get(t)), sb is not None and tc.get(t) == sb)
        w.check("c4", role, f"Orders count = DB ({db_ord}) and = before ({bp.get('orders')})", str(tc.get("orders")),
                tc.get("orders") == db_ord == bp.get("orders"))
        w.step(page, "c2", side, role, user, f"{PRESET}: Orders {tc.get('orders')}, Invoices {tc.get('invoices')}, "
               f"Payments {tc.get('payments')}. Open Invoices.", click=tab(page, "Invoices"),
               pins=[pin(tab(page, "Invoices"), f"{tc.get('invoices')} = DB {db_proj_inv + db_npe_inv}; before "
                         f"{bp.get('invoices')} + {bn.get('invoices')}.",
                         "info" if tc.get("invoices") == db_proj_inv + db_npe_inv else "must"),
                     pin(tab(page, "Payments"), f"{tc.get('payments')} = DB {db_proj_pay + db_npe_pay}; before "
                         f"{bp.get('payments')} + {bn.get('payments')}.",
                         "info" if tc.get("payments") == db_proj_pay + db_npe_pay else "must")])
        settle(page, 4000)
        for t, cid, proj_n, npe_n, types in (
                ("Invoices", "c2", db_proj_inv, db_npe_inv, ["Non-Project Expense", "PO", "Project Expense", "WO"]),
                ("Payments", "c3", db_proj_pay, db_npe_pay, ["Non-Project Expense", "PO", "Project Expense", "WO"])):
            if t == "Payments":
                w.step(page, cid, side, role, user, "Open Payments.", click=tab(page, "Payments"))
                settle(page, 4000)
            hs = heads(page)
            w.check(cid, role, f"{t}: the first column is Report Type", hs[0] if hs else "no table", bool(hs) and hs[0] == "Report Type")
            if t == "Payments":
                w.check("c3", role, "Payments: the UTR column reads \"UTR / Ref\"", ", ".join(hs), "UTR / Ref" in hs)
            badges = page.evaluate(ROWS)
            kinds = sorted({r.get("Report Type", "") for r in badges})
            w.step(page, cid, side, role, user, f"{t}: one table, Report Type first ({', '.join(kinds)} on the first "
                   "rows on screen). Open the Report Type filter.", click=funnel(page, "Report Type"),
                   pins=[pin(head(page, "Report Type"), f"Columns: {', '.join(hs)}.", "info")]
                   + ([pin(head(page, "UTR / Ref"), "UTR / Ref.", "info")] if t == "Payments" and "UTR / Ref" in hs else []))
            settle(page, 800)
            opts = options(page)
            want = [f"Non Project data ({npe_n})", f"Project data ({proj_n})"]
            w.check(cid, role, f"{t}: the Report Type filter offers {', '.join(want)} (DB)", ", ".join(opts), sorted(opts) == want)
            w.step(page, cid, side, role, user, f"The Report Type filter: {', '.join(opts)}. Escape, then open Type's filter.",
                   pins=[pin(page.locator("[cmdk-item]").first, f"{', '.join(opts)} (DB: {', '.join(want)}).",
                             "info" if sorted(opts) == want else "must")])
            page.keyboard.press("Escape")
            settle(page, 600)
            funnel(page, "Type").click()
            settle(page, 800)
            topts = [re.sub(r" \(\d+\)$", "", o) for o in options(page)]
            w.check(cid, role, f"{t}: Type offers {', '.join(types)}", ", ".join(options(page)), sorted(topts) == types)
            w.step(page, cid, side, role, user, f"{t} › Type filter: {', '.join(options(page))}. Escape.",
                   pins=[pin(page.locator("[cmdk-item]").first, ", ".join(options(page)),
                             "info" if sorted(topts) == types else "must")])
            page.keyboard.press("Escape")
            settle(page, 600)
        # Orders: PO + WO only, no Report Type column.
        w.step(page, "c4", side, role, user, "Open Orders.", click=tab(page, "Orders"))
        settle(page, 4000)
        hs = heads(page)
        w.check("c4", role, "Orders has no Report Type column", ", ".join(hs), "Report Type" not in hs)
        funnel(page, "Type").click()
        settle(page, 800)
        oo = options(page)
        w.check("c4", role, f"Orders › Type offers PO ({c['ord_po']}) and WO ({c['ord_wo']}) only", ", ".join(oo),
                sorted(oo) == [f"PO ({c['ord_po']})", f"WO ({c['ord_wo']})"])
        w.step(page, "c4", side, role, user, f"Orders: columns {', '.join(hs)}; Type offers {', '.join(oo)}. Escape.",
               pins=[pin(page.locator("[cmdk-item]").first, ", ".join(oo), "info"),
                     pin(page.locator("thead th").first, f"First column: {hs[0] if hs else '-'}.",
                         "info" if "Report Type" not in hs else "must")])
        page.keyboard.press("Escape")
        settle(page, 600)


# ---------------------------------------------------------------- c1: a saved link with the old report param
def saved_link(side: str) -> None:
    env = ENVS[side]
    role, user = "Admin", with_user("Admin")
    with session(env, user, PW) as (page, _):
        sidebar_ready(page)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)[:160]))
        # Errors a plain load of the page throws too (this env's own) are not the link's: read them first.
        page.goto(f"{base_url(env)}/reports?tab=audit_view")
        settle(page, 3500)
        plain = set(errors)
        state.setdefault("plain_errors", {})[side] = sorted(plain)
        keep()
        for rep in ("Non Project View", "All Project View"):
            errors.clear()
            page.goto(f"{base_url(env)}/reports?tab=audit_view&report={rep.replace(' ', '%20')}")
            settle(page, 3500)
            body = page.locator("main").inner_text() if page.locator("main").count() else ""
            errors[:] = [e for e in errors if e not in plain]
            ok = "Select date range" in body and not errors and not re.search(r"Something went wrong|Error", body)
            sel = page.locator("main").get_by_role("combobox")
            stxt = sel.first.inner_text().strip() if sel.count() else "no select"
            if side == "after":
                w.check("c1", role, f"a saved link with report={rep} opens Audit View normally (Step 1 shown, no error)",
                        f"{'Step 1 shown' if 'Select date range' in body else 'no Step 1'}; page errors beyond a plain load's "
                        f"({'; '.join(sorted(plain)) or 'none'}): "
                        f"{'; '.join(errors) or 'none'}; select: {stxt}", ok)
            else:
                w.check("c1", role, f"(before) a link with report={rep}", f"select reads {stxt}; errors: {'; '.join(errors) or 'none'}",
                        True, kind="info")
            w.step(page, "c1", side, role, user, f"A saved link (pasted into the address bar, as a user does with a "
                   f"bookmark): /reports?tab=audit_view&report={rep}.",
                   pins=[pin(page.get_by_text("Select date range", exact=True).first,
                             f"Opens normally; select: {stxt}." if ok else f"Did not open normally: {'; '.join(errors) or body[:80]}",
                             "info" if ok or side == "before" else "must")]
                   if page.get_by_text("Select date range", exact=True).count() else
                   [pin(page.locator("main").first, f"No Step 1 on the page. Errors: {'; '.join(errors) or 'none'}",
                        "must" if side == "after" else "info")])


# ---------------------------------------------------------------- c5: the new invoice columns, row by row
def invoice_rows(side: str) -> None:
    env, f = ENVS[side], facts(side)
    role, user = "Admin", with_user("Admin")
    with session(env, user, PW) as (page, _):
        open_audit(page, side, role, user, "c5")
        w.step(page, "c5", side, role, user, "Open Invoices.", click=tab(page, "Invoices"))
        settle(page, 4000)
        hs = heads(page)
        if side == "before":
            w.check("c5", role, "(before) Projects Data › Invoices columns", ", ".join(hs), True, kind="info")
            w.step(page, "c5", side, role, user, f"Develop's Invoices columns: {', '.join(hs)}.",
                   pins=[pin(page.locator("thead th").last, f"{len(hs)} columns; the last reads \"{hs[-1] if hs else ''}\".", "info")])
            return
        w.check("c5", role, "Invoices columns in the claimed order", ", ".join(hs), hs == INVOICE_COLUMNS)
        w.step(page, "c5", side, role, user, f"Invoices columns: {', '.join(hs)}.",
               pins=[pin(head(page, "Report Type"), "Report Type first." if hs[:1] == ["Report Type"] else f"First: {hs[:1]}",
                         "info" if hs == INVOICE_COLUMNS else "must")])
        w.step(page, "c5", side, role, user, "The last columns (the table scrolled sideways inside its box).",
               pins=[pin(page.locator("thead th").last, f"Last: \"{hs[-1] if hs else ''}\" (renamed from Invoice Amount).",
                         "info" if hs[-1:] == ["Invoice incl GST"] else "must")])
        sb = search_box(page)
        for key, s in f["samples"].items():
            if s.get("missing"):
                w.check("c5", role, f"Billing GST rule: {s['why']}", f"no such invoice in {PRESET} on this backup "
                        f"(chain counts: {f['chain']})", True, kind="info")
                continue
            sb.fill(s["invoice_no"])
            settle(page, 2500)
            rows = [r for r in page.evaluate(ROWS) if r.get("Invoice No.") == s["invoice_no"]]
            if not rows:
                w.check("c5", role, f"{s['why']}: searching its invoice no. finds its row", "row not found", False)
                w.step(page, "c5", side, role, user, f"Search \"{s['invoice_no']}\" ({s['why']}): its row is not listed.",
                       pins=[pin(sb, "Row not found.", "must")])
                continue
            r = rows[0]
            exp = {
                "Report Type": s["report_type"],
                "Vendor GST": s["vendor_gst"] or "—",
                "Vendor PAN": s["vendor_pan"] or "—",
                "Nirmaan Billing GST": s["billing"],
                "Invoice date": ddmmmyyyy(s["invoice_date"]),
                "Created On": ddmmmyyyy(s["created_on"]),
            }
            bad = []
            for k, v in exp.items():
                if r.get(k, "") != v:
                    bad.append(f"{k} \"{r.get(k)}\" (DB {v})")
            if not r.get("Type", "").startswith(s["type"]):
                bad.append(f"Type \"{r.get('Type')}\" (DB {s['type']})")
            for k, v in (("Invoiced excl GST", s["excl"]), ("GST Amount", s["gst"]), ("Invoice incl GST", s["incl"])):
                cell = r.get(k, "")
                if v is None:
                    if cell != "—":
                        bad.append(f"{k} \"{cell}\" (DB untyped: —)")
                elif num(cell) is None or abs(num(cell) - v) > 0.51:
                    bad.append(f"{k} \"{cell}\" (DB {v:,.2f})")
            seen = "; ".join(f"{k}: {r.get(k)}" for k in INVOICE_COLUMNS if k not in ("Against", "Project", "Vendor"))
            w.check("c5", role, f"{s['why']} ({s['invoice_no']}): every new cell = its DB record", "; ".join(bad) or seen,
                    not bad)
            row_loc = page.locator("tbody tr").filter(has_text=s["invoice_no"]).first
            w.step(page, "c5", side, role, user, f"Search \"{s['invoice_no']}\": {s['why']}.",
                   pins=[pin(row_loc, ("Matches the DB: " + "; ".join(f"{k} {exp[k]}" for k in ("Vendor GST", "Nirmaan Billing GST", "Created On"))
                                       + f"; excl {r.get('Invoiced excl GST')}, GST {r.get('GST Amount')}, incl {r.get('Invoice incl GST')}.")
                                      if not bad else "Differs from the DB: " + "; ".join(bad),
                             "info" if not bad else "must")])
        sb.fill("")
        settle(page, 1500)


# ---------------------------------------------------------------- c6: filters follow each other
def tick(page, column: str, label_start: str) -> None:
    funnel(page, column).click()
    settle(page, 700)
    option(page, label_start).click()
    settle(page, 1200)
    page.keyboard.press("Escape")
    settle(page, 800)


def clear(page, column: str) -> None:
    funnel(page, column).click()
    settle(page, 700)
    page.locator("[cmdk-item]").filter(has_text=re.compile(r"^Clear filters$")).first.click()
    settle(page, 1000)
    page.keyboard.press("Escape")
    settle(page, 800)


def filters(side: str) -> None:
    env = ENVS[side]
    role, user = "Admin", with_user("Admin")
    with session(env, user, PW) as (page, _):
        open_audit(page, side, role, user, "c6", record=False)
        tab(page, "Invoices").click()
        settle(page, 4000)
        if side == "before":
            funnel(page, "Type").click()
            settle(page, 700)
            oo = options(page)
            w.check("c6", role, "(before) Projects Data › Invoices › Type filter", ", ".join(oo), True, kind="info")
            w.step(page, "c6", side, role, user, f"Develop, {PRESET}, Projects Data › Invoices: the Type filter offers "
                   f"{', '.join(oo)}; no Vendor GST / PAN / Billing GST columns.",
                   pins=[pin(page.locator("[cmdk-item]").first, ", ".join(oo), "info")])
            return
        for col in ("Vendor GST", "Vendor PAN", "Nirmaan Billing GST"):
            w.step(page, "c6", side, role, user, f"Open the {col} filter.", click=funnel(page, col))
            settle(page, 800)
            oo = options(page)
            blank = [o for o in oo if o.startswith("(blank) (")]
            # Billing GST is never blank by its rule (it falls back to Bengaluru), so the app lists "(blank)" only
            # when some row is blank: a missing "(blank)" there contradicts the claim's words, not its data.
            never_blank = col == "Nirmaan Billing GST"
            w.check("c6", role, f"{col} has a filter with a \"(blank)\" choice", f"{len(oo)} options; {blank[0] if blank else 'no (blank)'}"
                    + (" (the column is never blank: it falls back to Bengaluru)" if never_blank and not blank else ""),
                    bool(blank), kind="should" if never_blank else "must")
            w.step(page, "c6", side, role, user, f"{col}: {len(oo)} choices, {blank[0] if blank else 'no (blank)'}. Escape.",
                   pins=[pin(page.locator("[cmdk-item]").filter(has_text=re.compile(r"^\(blank\)")).first if blank else
                             page.locator("[cmdk-item]").first,
                             blank[0] if blank else ("No (blank) choice: no row is blank (Bengaluru is the fallback), "
                                                     "so the claim's (blank) never shows here." if never_blank else
                                                     "No (blank) choice."),
                             "info" if blank else ("should" if never_blank else "must"))])
            page.keyboard.press("Escape")
            settle(page, 600)
        # Report Type = Project data: Type offers no Non-Project Expense.
        w.step(page, "c6", side, role, user, "Open the Report Type filter and tick Project data.", click=funnel(page, "Report Type"))
        settle(page, 700)
        w.step(page, "c6", side, role, user, "Tick Project data.", click=option(page, "Project data"))
        settle(page, 1200)
        page.keyboard.press("Escape")
        settle(page, 800)
        w.step(page, "c6", side, role, user, "Report Type = Project data. Open Type's filter.", click=funnel(page, "Type"))
        settle(page, 800)
        oo = options(page)
        ok = not any(o.startswith("Non-Project Expense") for o in oo)
        w.check("c6", role, "Report Type = Project data: Type offers no Non-Project Expense", ", ".join(oo), ok)
        w.step(page, "c6", side, role, user, f"Type now offers {', '.join(oo)}. Escape.",
               pins=[pin(page.locator("[cmdk-item]").first, ", ".join(oo), "info" if ok else "must")])
        page.keyboard.press("Escape")
        settle(page, 600)
        clear(page, "Report Type")
        tick(page, "Report Type", "Non Project data")
        w.step(page, "c6", side, role, user, "Report Type = Non Project data. Open Type's filter.", click=funnel(page, "Type"))
        settle(page, 800)
        oo = options(page)
        ok = len(oo) == 1 and oo[0].startswith("Non-Project Expense (")
        w.check("c6", role, "Report Type = Non Project data: Type offers only Non-Project Expense", ", ".join(oo), ok)
        w.step(page, "c6", side, role, user, f"Type offers {', '.join(oo)}. Tick Non-Project Expense.",
               click=option(page, "Non-Project Expense"),
               pins=[pin(page.locator("[cmdk-item]").first, ", ".join(oo), "info" if ok else "must")])
        settle(page, 1200)
        page.keyboard.press("Escape")
        settle(page, 600)
        # Then search a PO invoice's number: no Non-Project Expense row is left, but the ticked value stays as (0).
        # (Report Type cannot be switched to Project data here: with Type = Non-Project Expense it offers only Non
        # Project data, as the claim says.)
        clear(page, "Report Type")
        term = facts(side)["samples"]["typed_po"]["invoice_no"]
        search_box(page).fill(term)
        settle(page, 2500)
        w.step(page, "c6", side, role, user, f"Type = Non-Project Expense ticked, then search \"{term}\" (a PO invoice): "
               "no row holds both. Open Type's filter.", click=funnel(page, "Type"))
        settle(page, 800)
        oo = options(page)
        ok = "Non-Project Expense (0)" in oo
        w.check("c6", role, "a ticked value no row holds any more stays listed as \"(0)\"", ", ".join(oo), ok)
        w.step(page, "c6", side, role, user, f"Type: {', '.join(oo)}.",
               pins=[pin(page.locator("[cmdk-item]").filter(has_text=re.compile(r"^Non-Project Expense")).first
                         if any(o.startswith("Non-Project Expense") for o in oo) else page.locator("[cmdk-item]").first,
                         "Non-Project Expense (0) stays, ticked, so it can be unticked." if ok else
                         "The ticked Non-Project Expense is not listed as (0).", "info" if ok else "must")])
        page.keyboard.press("Escape")
        settle(page, 600)
        search_box(page).fill("")
        settle(page, 1500)
        clear(page, "Type")


# ---------------------------------------------------------------- c7 c8 c10: cards, badges, export
def export_csv(page, side: str, name: str) -> tuple[list[str], list[dict], Path]:
    page.on("dialog", lambda d: d.accept())
    with page.expect_download(timeout=120_000) as dl:
        page.get_by_role("button", name="Export", exact=True).click()
    d = dl.value
    dest = out / "downloads" / f"{side}-{name}-{d.suggested_filename}"
    dest.parent.mkdir(exist_ok=True)
    d.save_as(str(dest))
    rows = list(csv.reader(io.StringIO(dest.read_text(encoding="utf-8-sig"))))
    hdr, body = (rows[0], rows[1:]) if rows else ([], [])
    return hdr, [dict(zip(hdr, r)) for r in body], dest


def cards(side: str) -> None:
    env, f = ENVS[side], facts(side)
    c, s, v = f["counts"], f["sums"], f["vendor"]
    role, user = "Admin", with_user("Admin")
    with session(env, user, PW) as (page, _):
        open_audit(page, side, role, user, "c7", record=False)
        w.step(page, "c8", side, role, user, f"{PRESET}: open Invoices.", click=tab(page, "Invoices"))
        settle(page, 4500)
        line = context_line(page).inner_text()
        whole = tab_counts(page)
        if side == "after":
            w.check("c7", role, "Invoices: no \"Project data + Non Project data\" label in the context line", " ".join(line.split()),
                    "Project data + Non Project data" not in line)
            card = read_card(page, "Invoice incl GST", "invoices")
            proj_n, npe_n = c["inv_vi"] + c["inv_pe"], c["inv_npe"]
            sp = card["split"]
            p_, n_ = sp.get("Project data", {}), sp.get("Non Project data", {})
            ok_cnt = p_.get("count") == proj_n and n_.get("count") == npe_n and card["count"] == proj_n + npe_n
            w.check("c8", role, f"Invoice incl GST card: Project data ({proj_n}) + Non Project data ({npe_n}) = its count (DB)",
                    f"{p_.get('count')} + {n_.get('count')}; card {card['count']}", ok_cnt)
            ok_amt = (p_.get("value") is not None and n_.get("value") is not None
                      and abs(p_["value"] - s["inv_project"]) <= compact_tol(s["inv_project"])
                      and abs(n_["value"] - s["inv_nonproject"]) <= compact_tol(s["inv_nonproject"])
                      and card["figure"] is not None
                      and abs(p_["value"] + n_["value"] - card["figure"]) <= compact_tol(s["inv_project"]) + compact_tol(s["inv_nonproject"]))
            w.check("c8", role, f"the two amounts = DB (₹{s['inv_project']:,.0f} / ₹{s['inv_nonproject']:,.0f}) and add up to "
                    "the card's figure (to the shown precision)",
                    f"{p_.get('text')} + {n_.get('text')}; card ₹{card['figure']:,.0f}" if card["figure"] else card["text"][:200], ok_amt)
            w.check("c8", role, "the card is labelled \"Invoice incl GST\"", card["text"][:60], card["text"].upper().startswith("INVOICE INCL GST"))
            w.step(page, "c8", side, role, user, f"Invoice incl GST card, unfiltered: ₹{card['figure'] or 0:,.0f}, "
                   f"{card['count']} invoices; {p_.get('text')} ({p_.get('count')}) · {n_.get('text')} ({n_.get('count')}).",
                   pins=[pin(summary_card(page, "Invoice incl GST"),
                             f"DB: Project data ₹{s['inv_project']:,.0f} ({proj_n}), Non Project data ₹{s['inv_nonproject']:,.0f} "
                             f"({npe_n}).", "info" if ok_cnt and ok_amt else "must"),
                         pin(context_line(page), "No \"Project data + Non Project data\" label." if
                             "Project data + Non Project data" not in line else "The old label is still shown.",
                             "info" if "Project data + Non Project data" not in line else "must")])
        else:
            w.check("c8", role, "(before) the Invoices cards", " ".join(line.split())[:120], True, kind="info")
            w.step(page, "c8", side, role, user, "Develop, Projects Data › Invoices: the cards (\"Invoice amount\", no "
                   "Project / Non Project line).",
                   pins=[pin(page.get_by_role("group", name=re.compile(r"summary$")).first, "Develop's cards.", "info")])
        if not v:
            w.check("c7", role, "a vendor to filter on", f"no vendor with an old and a typed invoice in {PRESET}", False)
            return
        # Filter one vendor.
        w.step(page, "c7", side, role, user, f"Open the Vendor filter to pick one vendor ({v['count']} invoices in "
               f"{PRESET} by the DB, one of them old).", click=funnel(page, "Vendor"))
        settle(page, 800)
        page.locator("[cmdk-input]").first.fill(v["name"])
        settle(page, 1000)
        w.step(page, "c7", side, role, user, f"Tick {v['name']}.", click=option(page, v["name"]))
        settle(page, 1500)
        page.keyboard.press("Escape")
        settle(page, 1500)
        shown = table_total(page)
        now = tab_counts(page)
        if side == "after":
            card = read_card(page, "Invoice incl GST", "invoices")
            line = context_line(page).inner_text()
            w.check("c7", role, f"Vendor filter on: the table shows the vendor's {v['count']} invoices (DB)", str(shown),
                    shown == v["count"])
            w.check("c7", role, f"the card's count = the table's ({shown}) and its figure = DB sum ₹{v['sum']:,.0f}",
                    f"card {card['count']} invoices, ₹{card['figure'] or 0:,.0f}",
                    card["count"] == shown and card["figure"] is not None and abs(card["figure"] - round(v["sum"])) <= 1)
            w.check("c7", role, f"the tab counts stay whole-range ({whole})", str(now), now == whole)
            badge_ok = "Filters:" in line and f"Vendor: {v['name']}" in line
            w.check("c7", role, f"the context line shows \"Filters:\" and \"Vendor: {v['name']}\"", " ".join(line.split()), badge_ok)
            sp = card["split"]
            split_ok = (sp.get("Project data", {}).get("count", -1) + sp.get("Non Project data", {}).get("count", -1) == card["count"])
            w.check("c8", role, "filtered: the Project / Non Project counts add up to the card's count",
                    f"{sp.get('Project data', {}).get('count')} + {sp.get('Non Project data', {}).get('count')} vs {card['count']}",
                    split_ok)
            w.step(page, "c7", side, role, user, f"Vendor = {v['name']}: the table shows {shown}; the card says "
                   f"{card['count']} invoices, ₹{card['figure'] or 0:,.0f}; tabs still {now.get('invoices')}.",
                   pins=[pin(summary_card(page, "Invoice incl GST"),
                             f"DB: {v['count']} invoices, ₹{v['sum']:,.0f}.",
                             "info" if card["count"] == shown == v["count"] and card["figure"] is not None and abs(card["figure"] - round(v["sum"])) <= 1 else "must"),
                         pin(page.locator('[role="tabpanel"] span').filter(has_text=re.compile(r"^Vendor: ")).first
                             if badge_ok else context_line(page),
                             f"Badge \"Vendor: {v['name']}\"." if badge_ok else "No Vendor badge.", "info" if badge_ok else "must"),
                         pin(tab(page, "Invoices"), f"Tab count {now.get('invoices')}: whole range.", "info" if now == whole else "must")])
        else:
            line = context_line(page).inner_text()
            w.check("c7", role, "(before) Vendor filter on: table rows / cards", f"table {shown}; context line: {' '.join(line.split())[:120]}",
                    True, kind="info")
            w.step(page, "c7", side, role, user, f"Develop, Vendor = {v['name']}: the table shows {shown}.",
                   pins=[pin(page.get_by_role("group", name=re.compile(r"summary$")).first,
                             "Develop's cards with the filter on.", "info")])
        # c10 Export with the vendor filter on.
        hdr, body, dest = export_csv(page, side, "invoices-vendor")
        olds = [r for r in body if r.get("Invoice No.", "").strip() in v["old_invoice_nos"]]
        state.setdefault("export", {})[side] = {"file": str(dest), "headers": hdr, "rows": len(body)}
        keep()
        toast = page.get_by_text(re.compile(r"rows exported")).first
        if side == "after":
            w.check("c10", role, f"the CSV has the table's filtered count ({shown}) of rows", f"{len(body)} rows ({dest.name})",
                    len(body) == shown)
            w.check("c10", role, "the CSV headers are the c5 columns in order", ", ".join(hdr), hdr == INVOICE_COLUMNS)
            empty_ok = bool(olds) and all(r.get("Invoiced excl GST", "x") == "" and r.get("GST Amount", "x") == "" for r in olds)
            w.check("c10", role, f"the old invoice(s) {', '.join(v['old_invoice_nos'][:3])}: excl GST and GST cells empty",
                    "; ".join(f"{r.get('Invoice No.')}: excl \"{r.get('Invoiced excl GST')}\", GST \"{r.get('GST Amount')}\"" for r in olds)
                    or "not in the CSV", empty_ok)
            w.step(page, "c10", side, role, user, f"Export with Vendor = {v['name']}: the browser's download (caught by "
                   f"Playwright, saved as downloads/{dest.name}) holds {len(body)} rows and {len(hdr)} columns.",
                   pins=[pin(toast if toast.count() else page.get_by_role("button", name="Export", exact=True),
                             f"CSV: {len(body)} rows (table {shown}); headers {'in the c5 order' if hdr == INVOICE_COLUMNS else 'differ: ' + ', '.join(hdr)}; "
                             f"old invoice excl/GST {'empty' if empty_ok else 'not empty'}.",
                             "info" if len(body) == shown and hdr == INVOICE_COLUMNS and empty_ok else "must")])
        else:
            w.check("c10", role, "(before) Export with the vendor filter", f"{len(body)} rows; headers {', '.join(hdr)}", True, kind="info")
            w.step(page, "c10", side, role, user, f"Develop: Export with Vendor = {v['name']}: {len(body)} rows, headers "
                   f"{', '.join(hdr)}.", pins=[pin(toast if toast.count() else page.get_by_role("button", name="Export", exact=True),
                                                    f"{len(body)} rows; {len(hdr)} columns.", "info")])
            return
        # Search badge, then clear everything.
        term = v["name"].split()[0]
        search_box(page).fill(term)
        settle(page, 2500)
        line = context_line(page).inner_text()
        sbadge = f"Search: “{term}”"
        card = read_card(page, "Invoice incl GST", "invoices")
        shown2 = table_total(page)
        w.check("c7", role, f"a search adds the badge \"{sbadge}\" and the card follows it", f"{' '.join(line.split())}; card "
                f"{card['count']}, table {shown2}", sbadge in line and card["count"] == shown2)
        w.step(page, "c7", side, role, user, f"Search \"{term}\" on top of the vendor filter: badge shown; card {card['count']}, "
               f"table {shown2}.", pins=[pin(page.locator('[role="tabpanel"] span').filter(has_text=re.compile(r"^Search: ")).first
                                            if sbadge in line else context_line(page),
                                            f"\"{sbadge}\"" if sbadge in line else "No search badge.",
                                            "info" if sbadge in line else "must")])
        search_box(page).fill("")
        settle(page, 1500)
        clear(page, "Vendor")
        settle(page, 1500)
        line = context_line(page).inner_text()
        card = read_card(page, "Invoice incl GST", "invoices")
        w.check("c7", role, "cleared: no \"Filters:\" and the card back to the whole range",
                f"{' '.join(line.split())}; card {card['count']}", "Filters:" not in line and card["count"] == whole.get("invoices"))
        w.step(page, "c7", side, role, user, f"Search and Vendor filter cleared: no badges; card {card['count']} invoices.",
               pins=[pin(context_line(page), "No \"Filters:\"." if "Filters:" not in line else "Badges still shown.",
                         "info" if "Filters:" not in line else "must")])
        # Payments: Net paid card split; no label. Orders: PO + WO label.
        w.step(page, "c8", side, role, user, "Open Payments.", click=tab(page, "Payments"))
        settle(page, 4500)
        line = context_line(page).inner_text()
        card = read_card(page, "Net paid", "payments")
        sp = card["split"]
        p_, n_ = sp.get("Project data", {}), sp.get("Non Project data", {})
        proj_n, npe_n = c["pay_pp"] + c["pay_pe"], c["pay_npe"]
        ok_cnt = p_.get("count") == proj_n and n_.get("count") == npe_n and card["count"] == proj_n + npe_n
        ok_amt = (p_.get("value") is not None and n_.get("value") is not None
                  and abs(p_["value"] - s["pay_project"]) <= compact_tol(s["pay_project"])
                  and abs(n_["value"] - s["pay_nonproject"]) <= compact_tol(s["pay_nonproject"])
                  and card["figure"] is not None
                  and abs(p_["value"] + n_["value"] - card["figure"]) <= compact_tol(s["pay_project"]) + compact_tol(s["pay_nonproject"]))
        w.check("c8", role, f"Net paid card: Project data ({proj_n}) + Non Project data ({npe_n}) = its count (DB)",
                f"{p_.get('count')} + {n_.get('count')}; card {card['count']}", ok_cnt)
        w.check("c8", role, f"Net paid amounts = DB (₹{s['pay_project']:,.0f} / ₹{s['pay_nonproject']:,.0f}), adding up to the figure",
                f"{p_.get('text')} + {n_.get('text')}; card ₹{card['figure'] or 0:,.0f}", ok_amt)
        w.check("c7", role, "Payments: no \"Project data + Non Project data\" label", " ".join(line.split()),
                "Project data + Non Project data" not in line)
        w.step(page, "c8", side, role, user, f"Net paid card: ₹{card['figure'] or 0:,.0f}, {card['count']} payments; "
               f"{p_.get('text')} ({p_.get('count')}) · {n_.get('text')} ({n_.get('count')}).",
               pins=[pin(summary_card(page, "Net paid"), f"DB: Project data ₹{s['pay_project']:,.0f} ({proj_n}), Non Project "
                         f"data ₹{s['pay_nonproject']:,.0f} ({npe_n}).", "info" if ok_cnt and ok_amt else "must")])
        w.step(page, "c7", side, role, user, "Open Orders.", click=tab(page, "Orders"))
        settle(page, 4000)
        line = context_line(page).inner_text()
        w.check("c7", role, "Orders still shows \"PO + WO\"", " ".join(line.split()), "PO + WO" in line)
        w.step(page, "c7", side, role, user, "Orders' context line.",
               pins=[pin(context_line(page).get_by_text("PO + WO", exact=True).first if "PO + WO" in line else context_line(page),
                         "\"PO + WO\" shown." if "PO + WO" in line else "No \"PO + WO\".", "info" if "PO + WO" in line else "must")])


# ---------------------------------------------------------------- c9: layout
LAYOUT = """() => {
  const right = el => { let m = -1e9; for (const d of el.querySelectorAll('*')) { const r = d.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) m = Math.max(m, r.right); } return m; };
  const t = document.querySelector('table'); if (!t) return null;
  let box = t.parentElement; while (box && !['auto', 'scroll'].includes(getComputedStyle(box).overflowX)) box = box.parentElement;
  const hs = [...t.querySelectorAll('thead th')];
  const heads = hs.map(th => { const r = th.getBoundingClientRect(); return {name: th.innerText.trim(), w: Math.round(r.width),
      over: Math.round(right(th) - r.right), wraps: th.querySelector('span,div') ? th.getBoundingClientRect().height > 60 : false}; });
  const cells = []; const clamped = [];
  for (const tr of t.querySelectorAll('tbody tr')) {
    [...tr.querySelectorAll('td')].forEach((td, i) => {
      const name = hs[i] ? hs[i].innerText.trim() : '#' + i; const r = td.getBoundingClientRect();
      const over = right(td) - r.right;
      if (over > 1) cells.push({col: name, text: td.innerText.trim().slice(0, 40), over: Math.round(over)});
      if (name === 'Project' || name === 'Vendor') {
        for (const d of [td, ...td.querySelectorAll('*')]) { const cs = getComputedStyle(d);
          const cut = (cs.textOverflow === 'ellipsis' && d.scrollWidth > d.clientWidth + 1)
            || (cs.webkitLineClamp && cs.webkitLineClamp !== 'none' && d.scrollHeight > d.clientHeight + 1);
          if (cut || td.innerText.includes('…')) { clamped.push({col: name, text: td.innerText.trim().slice(0, 60)}); break; } }
      }
    });
  }
  return {pageOver: document.documentElement.scrollWidth - window.innerWidth,
          boxScroll: box ? box.scrollWidth - box.clientWidth : null, heads, cells: cells.slice(0, 12),
          cellCount: cells.length, clamped: clamped.slice(0, 8), clampedCount: clamped.length,
          rows: t.querySelectorAll('tbody tr').length};
}"""


def layout(side: str) -> None:
    env = ENVS[side]
    role, user = "Admin", with_user("Admin")
    with session(env, user, PW) as (page, _):
        open_audit(page, side, role, user, "c9", record=False)
        for width in (1440, 1280):
            page.set_viewport_size({"width": width, "height": 900})
            settle(page, 1200)
            for t in ("Orders", "Invoices", "Payments"):
                tab(page, t).click()
                settle(page, 4500)
                m = page.evaluate(LAYOUT)
                state.setdefault("layout", {})[f"{side}-{width}-{t}"] = m
                keep()
                if not m:
                    w.check("c9", role, f"{width}px {t}: a table", "none", False, kind="must" if side == "after" else "info")
                    continue
                bad_h = [h for h in m["heads"] if h["over"] > 1]
                bad_c, clamped = m["cells"], m["clamped"]
                seen = (f"headers over their edge: {', '.join(h['name'] + ' +' + str(h['over']) + 'px' for h in bad_h) or 'none'}; "
                        f"cells over: {m['cellCount']} ({', '.join(c['col'] + ' ' + repr(c['text']) for c in bad_c[:4]) or 'none'}); "
                        f"Project/Vendor cut with …: {m['clampedCount']}; page sideways {m['pageOver']}px; table box scrolls "
                        f"{m['boxScroll']}px; {m['rows']} rows on screen")
                kind = "must" if side == "after" else "info"
                if side == "after":
                    w.check("c9", role, f"{width}px {t}: no header or cell runs into the next column", seen, not bad_h and not bad_c, kind=kind)
                    w.check("c9", role, f"{width}px {t}: Project and Vendor show whole names (no …)", f"{m['clampedCount']} cut: "
                            + ", ".join(repr(c['text']) for c in clamped[:3]), m["clampedCount"] == 0, kind=kind)
                    w.check("c9", role, f"{width}px {t}: the page does not scroll sideways"
                            + ("; the table scrolls inside its box" if t == "Invoices" else ""),
                            f"page {m['pageOver']}px; box {m['boxScroll']}px",
                            m["pageOver"] <= 0 and (t != "Invoices" or (m["boxScroll"] or 0) >= 0), kind=kind)
                else:
                    w.check("c9", role, f"(before) {width}px {t}", seen, True, kind="info")
                pins = []
                for h in bad_h[:2]:
                    pins.append(pin(head(page, h["name"]), f"Header \"{h['name']}\" runs {h['over']}px past its column.",
                                    "should" if side == "after" else "info"))
                for cc in bad_c[:2]:
                    loc = page.locator("tbody td").filter(has_text=cc["text"][:20]).first if cc["text"] else page.locator("tbody").first
                    pins.append(pin(loc, f"{cc['col']} cell \"{cc['text']}\" runs {cc['over']}px past its column.",
                                    "should" if side == "after" else "info"))
                for cc in clamped[:1]:
                    pins.append(pin(page.locator("tbody td").filter(has_text=cc["text"][:20]).first,
                                    f"{cc['col']} cut short: \"{cc['text']}\".", "should" if side == "after" else "info"))
                if not pins:
                    pins = [pin(page.locator("thead").first, f"All headers inside their columns; page sideways "
                                f"{m['pageOver']}px; table box scrolls {m['boxScroll']}px.", "info")]
                try:
                    w.step(page, "c9", side, role, user, f"{width}×900, sidebar open, {t}: {seen}.", pins=pins)
                except RuntimeError:
                    w.step(page, "c9", side, role, user, f"{width}×900, sidebar open, {t}: {seen}.",
                           pins=[pin(page.locator("thead").first, "Measured (the cut cell is off this screen).", "info")])
        page.set_viewport_size({"width": 1440, "height": 900})


# ---------------------------------------------------------------- c11: roles
def roles(side: str) -> None:
    env, f = ENVS[side], facts(side)
    c = f["counts"]
    for role in ("Accountant", "Accountant Lead", "Procurement Executive", "PMO Executive"):
        user = with_user(role)
        with session(env, user, PW) as (page, _):
            sidebar_ready(page)
            rep = menu(page).get_by_text("Reports", exact=True)
            if not rep.count():
                ok = role in ("Procurement Executive", "PMO Executive")
                w.check("c11", role, "sees Audit View" if not ok else "does not see the Audit View tab",
                        "no Reports in the sidebar", ok, kind="must" if side == "after" else "info")
                w.step(page, "c11", side, role, user, f"{role}: no Reports entry in the sidebar.",
                       pins=[pin(menu(page).first, "No Reports.", "info" if ok else ("must" if side == "after" else "info"))])
                continue
            w.step(page, "c11", side, role, user, f"{role}: open Reports.", click=rep)
            settle(page, 3000)
            av = page.get_by_role("button", name="Audit View", exact=True)
            has = av.count() > 0
            if role in ("Procurement Executive", "PMO Executive"):
                w.check("c11", role, "does not see the Audit View tab", "shown" if has else "not shown", not has,
                        kind="must" if side == "after" else "info")
                bar = page.get_by_role("button", name="Projects", exact=True).first
                w.step(page, "c11", side, role, user, f"{role}: the report tabs, no Audit View." if not has else
                       f"{role}: Audit View is shown.", pins=[pin(av if has else bar, "Audit View shown." if has else
                                                                  "No Audit View tab among the report tabs.",
                                                                  ("must" if side == "after" else "info") if has else "info")])
                continue
            if not has:
                w.check("c11", role, "sees Audit View", "not shown", False, kind="must" if side == "after" else "info")
                w.step(page, "c11", side, role, user, f"{role}: no Audit View tab.", pins=[pin(page.locator("main").first,
                       "No Audit View.", "must" if side == "after" else "info")])
                continue
            w.step(page, "c11", side, role, user, f"{role}: open Audit View.", click=av)
            settle(page, 2500)
            date_box(page).click()
            settle(page, 600)
            page.get_by_role("button", name=PRESET, exact=True).click()
            settle(page, 800)
            page.keyboard.press("Escape")
            settle(page, 3000)
            w.step(page, "c11", side, role, user, f"{PRESET} picked; open Invoices.", click=tab(page, "Invoices"))
            settle(page, 4500)
            hs = heads(page)
            tc = tab_counts(page)
            if side == "after":
                want = c["inv_vi"] + c["inv_pe"] + c["inv_npe"]
                ok = hs[:1] == ["Report Type"] and tc.get("invoices") == want
                w.check("c11", role, f"sees the merged Invoices table (Report Type first, {want} rows)",
                        f"first column {hs[:1]}; Invoices {tc.get('invoices')}", ok)
            else:
                ok = True
                w.check("c11", role, "(before) sees Audit View", f"Invoices {tc.get('invoices')}; columns {', '.join(hs)}", True, kind="info")
            w.step(page, "c11", side, role, user, f"{role}: Invoices {tc.get('invoices')}, columns start "
                   f"{', '.join(hs[:3])}.", pins=[pin(page.locator("thead th").first, f"First column: {hs[0] if hs else '-'}.",
                                                       "info" if ok else "must")])


PLAN = [("c1", select_and_counts), ("c1", saved_link), ("c5", invoice_rows), ("c6", filters), ("c7", cards),
        ("c9", layout), ("c11", roles)]


def guarded(cid: str, fn, side: str) -> None:
    w.data["errors"] = [e for e in w.data.get("errors", []) if not (e["fn"] == fn.__name__ and e["args"] == [side])]
    steps, checks = len(w.data["steps"]), len(w.data["checks"])
    try:
        fn(side)
    except Exception as e:
        traceback.print_exc()
        del w.data["steps"][steps:], w.data["checks"][checks:]
        w.data.setdefault("errors", []).append({"fn": fn.__name__, "args": [side], "change": cid,
                                               "error": f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"})
    w.save()


def finish() -> None:
    by_fn = {"select_and_counts": ["c1", "c2", "c3", "c4"], "saved_link": ["c1"], "invoice_rows": ["c5"],
             "filters": ["c6"], "cards": ["c7", "c8", "c10"], "layout": ["c9"], "roles": ["c11"]}
    for c in w.data["changes"]:
        if not any(x["change"] == c["id"] for x in w.data["steps"] + w.data["checks"]):
            w.status(c["id"], "not_walked", "the walk recorded nothing for it")
            continue
        bad = [k for k in w.data["checks"] if k["change"] == c["id"] and not k["ok"] and k["kind"] == "must"]
        musts = [p for s in w.data["steps"] if s["change"] == c["id"] for p in s["pins"] if p["kind"] == "must"]
        errs = [e for e in w.data.get("errors", []) if c["id"] in by_fn.get(e["fn"], [e["change"]])]
        w.status(c["id"], "failed" if bad or musts or errs else "seen",
                 "; ".join([f"{k['role']}: expected {k['expect']}, saw {k['seen']}" for k in bad]
                           + [f"walk stopped in {e['fn']}({', '.join(e['args'])}): {e['error']}" for e in errs]))


if a.mode == "setup":
    setup()
elif a.mode in ("before", "after"):
    for cid, fn in PLAN:
        if not a.only or fn.__name__ in a.only:
            guarded(cid, fn, a.mode)
    print(w.save())
    print(json.dumps(w.data.get("errors", []), indent=1))
else:
    finish()
    print(w.save())
    for c in w.data["changes"]:
        print(c["id"], c["status"], c["reason"][:300])
