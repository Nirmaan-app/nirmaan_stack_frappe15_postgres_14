"""Walk the Vendor Code and Vendors tabs commits (986ac3eb2..2411b7deb on develop, no PR) on their env and on an env of
develop before them, before vs after. Claims c1-c9 are the five commit messages, as the task brief splits them.

    python3 .claude/skills/pr-walk/bin/walk_branch_vendor_code.py <out dir> --after <env> --before <env> [function ...]

Run from the checkout root with both envs served (`devenv.sh serve <env> --wait`), with plain python3 where Playwright
sits in the user's site-packages. At the start it reads every expected count, code and record from each env's own DB
(`db/`), proves each walking user can see the vendors it walks, and sets the walk's password for them on both envs.
Function names after the options run only those (a trial). The before side runs first; on each side the Add / Edit
Vendor walk (c1, c2) runs last, as it writes: two `_Test VC` vendors on the after env, one on the before env, each with
a made-up GSTIN (correct check digit) and a PAN no vendor holds. Nothing is uploaded.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import random
import re
import string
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
ap.add_argument("only", nargs="*")
ap.add_argument("--after", required=True)
ap.add_argument("--before", required=True)
ap.add_argument("--password", default="WalkPw-VC")
ap.add_argument("--data-note", default="")
a = ap.parse_args()
out = Path(a.out).expanduser()
out.mkdir(parents=True, exist_ok=True)
os.environ["VERIFY_OUT"] = str(out / "drive")

from drive import session  # noqa: E402
from feature_walk import PRELUDE, is_locked, sidebar_ready  # noqa: E402
from record import Walk, pin  # noqa: E402

DEVENV = str(ROOT / "scripts/devenv/devenv.sh")
ENVS = {"after": a.after, "before": a.before}
PW = a.password
# Audit View ranges to try, newest first: the walk takes the first in which a vendor has rows on every tab (FACTS).
PRESETS = [("FY 26-27", "2026-04-01", "2027-03-31"), ("FY 25-26", "2025-04-01", "2026-03-31")]
PROFILES = {"Admin": "Nirmaan Admin Profile", "Accountant": "Nirmaan Accountant Profile",
            "Procurement Lead": "Nirmaan Procurement Lead Profile",
            "Procurement Executive": "Nirmaan Procurement Executive Profile"}
EXPENSE = "Expense Vendor"
PO_WO_TYPES = ["Material", "Service", "Material & Service"]
IFSC = "SBIN0005943"

w = Walk(out, pr={"number": "develop 986ac3eb2..2411b7deb + 4626668e9, 272b54120",
                  "title": "Vendor Code (read from the GSTIN) and the Vendors list's PO/WO and Expense tabs",
                  "url": "", "author": "", "head": "095f356b5", "base": "1c25e7fa6"},
         envs=ENVS, data_note=a.data_note)
w.data["errors"] = []

w.change("c0", "0 · Walk users see the records",
         "Every walking user (Admin, Accountant, Procurement) sees every vendor on both envs, and the vendors the walk "
         "opens by id, so an empty list is never mistaken for a fault of the change.")
w.change("c1", "1 · Vendor Code set on every save",
         "Vendors.vendor_code is read-only, read from the GSTIN (6th, 1st-2nd, 8th-11th, 13th characters: "
         "29AARCA4819R2ZN -> C-29-4819-2) by Vendors.validate on every save: Add Vendor with a GSTIN gets the code, "
         "with none it stays blank; adding, changing or clearing the GSTIN in Edit Vendor follows. Not unique.")
w.change("c2", "2 · The forms never show it",
         "Add Vendor and Edit Vendor have no Vendor Code field (before = after).")
w.change("c3", "3 · Vendor Overview card",
         "Vendor Code sits next to GST Number on the vendor's Overview card, `--` for a vendor with no GSTIN.")
w.change("c4", "4 · Backfill patch",
         "v3_0.backfill_vendor_code wrote each existing vendor's code by the same rule: every vendor with a "
         "15-character GSTIN has the rule's code, every other one is blank. Codes may be shared.")
w.change("c5", "5 · Vendors list: PO/WO Vendors and Expense Vendors tabs",
         "\"All Vendors\" becomes \"PO/WO Vendors <n>\" and \"Expense Vendors <n>\" for everyone; \"Expense Vendors to "
         "clean up\" stays for Admin and the Accountants only. PO/WO lists no Expense Vendor; the Expense tab has no "
         "Type column; the open tab is kept in ?tab=, and a typed ?tab=cleanup opens PO/WO Vendors for anyone else. "
         "The count card above the list follows the tab (4626668e9): \"Total PO/WO Vendors\" / \"Total Expense Vendors\" "
         "with that tab's count, the same as its button; Add Vendor raises the PO/WO card and button by 1.")
w.change("c6", "6 · Type filter and Vendor Code search on the list",
         "PO/WO's Type filter is a fixed list: Material, Service, Material & Service. Each tab scopes its search and "
         "filters: a \"Vendor Code\" search finds that code's vendors on their own tab only.")
w.change("c7", "7 · Vendors table: Vendor Code column and Export",
         "A Vendor Code column after Nickname (shown by default); Export on each tab writes only that tab's vendors, "
         "with a Vendor Code column. Its headers are the column labels (272b54120): Vendor ID, Vendor Name, Type "
         "(PO/WO only), Status, Created On, never raw field names.")
w.change("c8", "8 · Reports › Vendors",
         "A Vendor Code column after Vendor Name, a \"Vendor Code\" search option, and the column in Export.")
w.change("c9", "9 · Reports › Audit View",
         "Orders, Invoices and Payments get a Vendor Code column right before Vendor (from the Vendors record, `—` "
         "when blank), a filter with \"N/A\" for blank, matched by the search, and in Export before Vendor.")

STATE = out / "state.json"
state: dict = json.loads(STATE.read_text()) if STATE.exists() else {}


def keep() -> None:
    STATE.write_text(json.dumps(state, indent=1, default=str))


# ---------------------------------------------------------------- DB
def db(env: str, name: str, code: str, *args: str):
    """Run `code` on the env DB (PRELUDE first); it must emit() one JSON line. Script and output kept under db/."""
    src = out / "db" / f"walk_branch_vendor_code.{env}.{name}.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(PRELUDE + code)
    res = subprocess.run([DEVENV, "script", env, str(src), *args], capture_output=True, text=True, timeout=900)
    src.with_suffix(".txt").write_text(res.stdout + res.stderr)
    line = next((ln for ln in res.stdout.splitlines() if ln.startswith("JSON ")), None)
    if line is None:
        raise RuntimeError(f"db {name} on {env}: no JSON line; see {src.with_suffix('.txt')}")
    return json.loads(line[5:])


FACTS = r'''
import re
PRESETS = json.loads(sys.argv[1])
q = lambda s, *a: frappe.db.sql(s, a, as_dict=True)
one = lambda s, *a: frappe.db.sql(s, a)[0][0]
has_code = frappe.db.has_column("Vendors", "vendor_code")
EXP = "Expense Vendor"
by_type = {r.vendor_type or "": r.n for r in q('select vendor_type, count(*) n from "tabVendors" group by 1')}
total = sum(by_type.values())
f = {"has_code": has_code, "by_type": by_type, "total": total,
     "po_wo": total - by_type.get(EXP, 0), "expense": by_type.get(EXP, 0)}

# The Overview vendors: newest ordinary vendor with a GSTIN, and newest one with none, each alone with its name.
alone = '(select count(*) from "tabVendors" o where o.vendor_name = v.vendor_name) = 1'
f["with_gst"] = q(f"""select v.name, v.vendor_name, v.vendor_gst {', v.vendor_code' if has_code else ''}
    from "tabVendors" v where coalesce(v.vendor_gst,'') != '' and v.vendor_type != %s and {alone}
    and v.vendor_name not like '\\_Test VC%%' order by v.creation desc limit 1""", EXP)[0]
f["no_gst"] = q(f"""select v.name, v.vendor_name, v.vendor_gst {', v.vendor_code' if has_code else ''}
    from "tabVendors" v where coalesce(v.vendor_gst,'') = '' and v.vendor_type != %s and {alone}
    and v.vendor_name not like '\\_Test VC%%' order by v.creation desc limit 1""", EXP)[0]
f["pincode"] = frappe.db.get_value("Pincodes", {}, "name", order_by="name asc")
f["expense_ids"] = frappe.get_all("Vendors", filters={"vendor_type": EXP}, pluck="name", limit=0)

if has_code:
    # The walk's own reading of the rule (not the app's vendor_code_from_gstin), so a wrong rule in the app shows.
    def normalize_gstin(g):
        return re.sub(r"\s+", "", g or "").upper()

    def walk_rule(g):
        g = normalize_gstin(g)
        return f"{g[5]}-{g[0:2]}-{g[7:11]}-{g[12]}" if len(g) == 15 else None

    rows = q('select name, vendor_name, vendor_gst, vendor_code, vendor_type from "tabVendors"')
    g15 = [r for r in rows if len(normalize_gstin(r.vendor_gst)) == 15]
    other = [r for r in rows if len(normalize_gstin(r.vendor_gst)) != 15]
    f["backfill"] = {
        "vendors": len(rows), "gstin15": len(g15), "others": len(other),
        "gstin15_wrong": [r.name for r in g15 if r.vendor_code != walk_rule(r.vendor_gst)],
        "sample": [{"name": r.name, "gstin": r.vendor_gst, "code": r.vendor_code, "walk_rule": walk_rule(r.vendor_gst)}
                   for r in g15[:3]],
        "others_not_blank": [r.name for r in other if r.vendor_code],
        "others_with_gst": len([r for r in other if (r.vendor_gst or "").strip()]),
        "test_vendors": len([r for r in rows if (r.vendor_name or "").startswith("_Test VC")]),
    }
    codes = {}
    for r in rows:
        if r.vendor_code:
            codes.setdefault(r.vendor_code, []).append({"name": r.name, "vendor_name": r.vendor_name, "type": r.vendor_type})

    def token_hits(code, types=None):
        toks = [t for t in re.split(r"[\s\-_/()]+", code.lower()) if t]
        return sorted(r.name for r in rows if r.vendor_code and all(t in r.vendor_code.lower() for t in toks)
                      and (types is None or (r.vendor_type == EXP) == (types == "expense")))

    shared = sorted((c for c, vs in codes.items() if len(vs) > 1), key=lambda c: (codes[c][0]["type"] == EXP, c))
    f["shared"] = [{"code": c, "vendors": codes[c], "token_hits": token_hits(c)} for c in shared]
    # The c6 / c8 pair: a shared code of ordinary vendors whose token search finds exactly its holders.
    # A real-looking code first: 0000 / 9999 in the PAN digits are the GST format's placeholder examples.
    real = sorted(f["shared"], key=lambda s: s["code"].split("-")[2] in ("0000", "9999"))
    pair = next((s for s in real if all(v["type"] != EXP for v in s["vendors"])
                 and s["token_hits"] == sorted(v["name"] for v in s["vendors"])), None)
    f["pair"] = pair
    exp_code = next((c for c, vs in sorted(codes.items()) if len(vs) == 1 and vs[0]["type"] == EXP
                     and token_hits(c) == [vs[0]["name"]]), None)
    f["expense_code"] = {"code": exp_code, "vendor": codes[exp_code][0]} if exp_code else None
    f["service"] = by_type.get("Service", 0)

    # Audit View: the first preset range in which a vendor whose code no other vendor holds has rows on every tab
    # (3-60 each); the range is picked from the data, as the vendor is.
    f["audit"] = None
    for label, F, T in PRESETS:
        FC, TC = F + " 00:00:00", T + " 23:59:59.999999"
        VI_W = """vi.status='Approved' and vi.document_type in ('Procurement Orders','Service Requests')
                  and vi.invoice_date between %s and %s"""
        EXP_W = "status='Paid' and invoice_date between %s and %s and trim(coalesce(invoice_ref,''))!=''"
        def tab_counts(v):
            return {
              "orders": one("""select count(*) from "tabProcurement Orders" where status not in ('Inactive','Cancelled','Merged')
                   and creation between %s and %s and vendor=%s""", FC, TC, v)
                + one("""select count(*) from "tabService Requests" where status='Approved' and creation between %s and %s
                   and vendor=%s""", FC, TC, v),
              "invoices": one(f'select count(*) from "tabVendor Invoices" vi where {VI_W} and vi.vendor=%s', F, T, v)
                + one(f'select count(*) from "tabProject Expenses" where {EXP_W} and vendor=%s', F, T, v),
              "payments": one("""select count(*) from "tabProject Payments" where status='Paid'
                   and document_type in ('Procurement Orders','Service Requests') and payment_date between %s and %s
                   and vendor=%s""", F, T, v)
                + one("""select count(*) from "tabProject Expenses" where status='Paid' and payment_date between %s and %s
                   and vendor=%s""", F, T, v),
            }
        cands = q(f"""select vi.vendor, count(*) n from "tabVendor Invoices" vi join "tabVendors" v on v.name = vi.vendor
            where {VI_W} and coalesce(v.vendor_code,'') != ''
            and (select count(*) from "tabVendors" o where o.vendor_code = v.vendor_code) = 1 and {alone}
            group by vi.vendor having count(*) between 3 and 40 order by count(*) desc, vi.vendor limit 40""", F, T)
        audit = None
        for c in cands:
            n = tab_counts(c.vendor)
            if all(3 <= x <= 60 for x in n.values()):
                v = frappe.db.get_value("Vendors", c.vendor, ["name", "vendor_name", "vendor_code"], as_dict=True)
                audit = {**v, "counts": n}
                break
        if audit:
            f["audit"] = audit
            f["range"] = {"label": label, "from": F, "to": T}
            f["range_totals"] = {
              "orders": one("""select count(*) from "tabProcurement Orders" where status not in ('Inactive','Cancelled','Merged')
                   and creation between %s and %s""", FC, TC)
                + one("""select count(*) from "tabService Requests" where status='Approved' and creation between %s and %s""",
                   FC, TC),
            }
            f["npe"] = {"invoices": one(f'select count(*) from "tabNon Project Expenses" where {EXP_W}', F, T),
                        "payments": one("""select count(*) from "tabNon Project Expenses" where status='Paid'
                                           and payment_date between %s and %s""", F, T)}
            break
emit(f)
'''

USERS_SQL = r'''
profiles = json.loads(sys.argv[1])
emit({r: candidates(p) for r, p in profiles.items()})
'''

SEES_SQL = r'''
users, ids = json.loads(sys.argv[1]), json.loads(sys.argv[2])
seen = {}
for u in users:
    frappe.set_user(u)
    seen[u] = {"vendors": len(frappe.get_list("Vendors", pluck="name", limit=0)),
               "walk_vendors": len(frappe.get_list("Vendors", filters={"name": ["in", ids]}, pluck="name", limit=0))}
frappe.set_user("Administrator")
emit({"seen": seen, "total": frappe.db.count("Vendors")})
'''

CODES_OF_SQL = r'''
args = json.loads(sys.argv[1])
out = {}
if args.get("ids"):
    out["by_id"] = {r.name: r.vendor_code for r in frappe.get_all("Vendors", filters={"name": ["in", args["ids"]]},
                                                                  fields=["name", "vendor_code", "vendor_type"])}
    out["type_by_id"] = {r.name: r.vendor_type for r in frappe.get_all("Vendors", filters={"name": ["in", args["ids"]]},
                                                                       fields=["name", "vendor_type"])}
if args.get("names"):
    rows = frappe.get_all("Vendors", filters={"vendor_name": ["in", args["names"]]}, fields=["vendor_name", "vendor_code"])
    by = {}
    for r in rows:
        by.setdefault(r.vendor_name, []).append(r.vendor_code)
    out["by_name"] = by
emit(out)
'''

VENDOR_ROW_SQL = r'''
name = sys.argv[1]
code = ", vendor_code" if frappe.db.has_column("Vendors", "vendor_code") else ""
r = frappe.db.sql(f"""select name, vendor_name, vendor_type, vendor_gst, vendor_pan{code} from "tabVendors"
    where vendor_name = %s order by creation desc limit 1""", name, as_dict=True)
emit(r[0] if r else None)
'''

PO_WO_COUNT_SQL = r'''
emit({"po_wo": frappe.db.count("Vendors", {"vendor_type": ["!=", "Expense Vendor"]})})
'''

FREE_IDS_SQL = r'''
pans, gsts = json.loads(sys.argv[1]), json.loads(sys.argv[2])
emit({"pans_held": [p for p in pans if frappe.db.exists("Vendors", {"vendor_pan": p})],
      "gsts_held": [g for g in gsts if frappe.db.exists("Vendors", {"vendor_gst": g})]})
'''


def setup() -> None:
    for side, env in ENVS.items():
        state[env] = db(env, "facts", FACTS, json.dumps(PRESETS))
        keep()
        print(env, json.dumps({k: v for k, v in state[env].items() if k != "expense_ids"}, default=str)[:4000])
    cands = db(a.after, "users", USERS_SQL, json.dumps(PROFILES))
    users = {}
    for role in PROFILES:
        if role in ("Procurement Lead", "Procurement Executive") and "Procurement" in users:
            continue
        for email in cands[role]:
            for env in ENVS.values():
                subprocess.run([DEVENV, "run", env, "set-password", email, PW], capture_output=True, text=True,
                               timeout=300, check=True)
            locked = False
            for env in ENVS.values():
                with session(env, email, PW) as (page, _):
                    locked = locked or is_locked(page)
            if not locked:
                users["Procurement" if role.startswith("Procurement") else role] = {"role": role, "email": email}
                break
        else:
            if not role.startswith("Procurement"):
                raise SystemExit(f"no unlocked {role} user")
    if "Procurement" not in users:
        raise SystemExit("no unlocked Procurement Lead or Procurement Executive user")
    state["users"] = users
    f = state[a.after]
    ids = [f["with_gst"]["name"], f["no_gst"]["name"]] + ([v["name"] for v in f["pair"]["vendors"]] if f.get("pair") else [])
    f["walk_ids"] = ids
    for env in ENVS.values():
        state[f"sees_{env}"] = db(env, "sees", SEES_SQL, json.dumps([u["email"] for u in users.values()]), json.dumps(ids))
    keep()
    print(json.dumps(users), json.dumps({k: v for k, v in state.items() if k.startswith("sees_")}))


# ---------------------------------------------------------------- screen helpers
def settle(page, ms: int = 1500) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def menu(page):
    return page.locator('[data-sidebar="menu-button"]')


def heads(page) -> list[str]:
    return [" ".join(h.split()) for h in page.locator("thead th").all_inner_texts()]


def head(page, name: str):
    return page.locator("thead th").filter(has_text=re.compile(rf"^\s*{re.escape(name)}\s*$")).first


def table_total(page) -> int | None:
    m = re.search(r"Page \d+ of \d+ \(\d+-\d+ of ([\d,]+)\)", page.locator("body").inner_text())
    return int(m.group(1).replace(",", "")) if m else None


def no_rows(page) -> bool:
    return table_total(page) is None and page.locator("tbody tr").filter(has_text=re.compile(r"No (results|data|records)", re.I)).count() > 0


def shown_total(page) -> int:
    t = table_total(page)
    if t is not None:
        return t
    return 0 if no_rows(page) else len(page.locator("tbody tr").all())


ROWS = """() => { const hs = [...document.querySelectorAll('thead th')].map(th => th.innerText.trim().replace(/\\s+/g, ' '));
  return [...document.querySelectorAll('tbody tr')].map(tr => { const o = {};
    [...tr.querySelectorAll('td')].forEach((td, i) => o[hs[i]] = td.innerText.trim());
    const a = tr.querySelector('a[href*="/vendors/"]'); if (a) o.__href = a.getAttribute('href'); return o; }); }"""


def rows(page) -> list[dict]:
    return page.evaluate(ROWS)


def user_of(key: str) -> tuple[str, str]:
    u = state["users"][key]
    return u["role"], u["email"]


def export_csv(page, side: str, name: str) -> tuple[list[str], list[dict], Path]:
    page.on("dialog", lambda d: d.accept())
    with page.expect_download(timeout=180_000) as dl:
        page.get_by_role("button", name="Export", exact=True).first.click()
    d = dl.value
    dest = out / "downloads" / f"{side}-{name}-{d.suggested_filename}"
    dest.parent.mkdir(exist_ok=True)
    d.save_as(str(dest))
    rs = list(csv.reader(io.StringIO(dest.read_text(encoding="utf-8-sig"))))
    hdr, body = (rs[0], rs[1:]) if rs else ([], [])
    return hdr, [dict(zip(hdr, r)) for r in body], dest


def search_field(page, field: str, text: str) -> None:
    """Pick the table's "search by" field, then type."""
    sel = page.locator("main").get_by_role("combobox").filter(has_text=re.compile(r"^(Vendor Name|Vendor ID|Vendor Code|Email|GST No\.|PAN No\.|Type|Name|ID)$")).first
    if sel.inner_text().strip() != field:
        sel.click()
        page.get_by_role("option", name=field, exact=True).click()
        settle(page, 500)
    box = page.locator("main input[placeholder^='Search']").first
    box.fill(text)
    settle(page, 2500)


def search_options(page) -> list[str]:
    sel = page.locator("main").get_by_role("combobox").filter(has_text=re.compile(r"^(Vendor Name|Name)$")).first
    sel.click()
    settle(page, 500)
    opts = [o.strip() for o in page.get_by_role("option").all_inner_texts()]
    page.keyboard.press("Escape")
    settle(page, 400)
    return opts


# ---------------------------------------------------------------- the Vendors list
def view_group(page):
    return page.locator('[role="group"][aria-label="Vendors view"]')


def view_button(page, label: str):
    return view_group(page).locator("button").filter(has_text=re.compile(rf"^\s*{re.escape(label)}\s*(\d[\d,]*)?\s*$")).first


def view_buttons(page) -> list[str]:
    g = view_group(page)
    return [" ".join(t.split()) for t in g.locator("button").all_inner_texts()] if g.count() else []


def pressed(page) -> str:
    b = view_group(page).locator('button[aria-pressed="true"]')
    return " ".join(b.first.inner_text().split()) if b.count() else ""


def open_vendors(page, cid: str, side: str, role: str, user: str, record: bool = True) -> None:
    """Sidebar Vendors (Admin and PMO: under Admin Options), as the role gets there."""
    def click(caption, target):
        if record:
            w.step(page, cid, side, role, user, caption, click=target)
        else:
            target.first.click()
            page.wait_for_load_state("networkidle")

    sidebar_ready(page)
    top = menu(page).get_by_text("Vendors", exact=True)
    sub = page.locator('[data-sidebar="menu-sub-button"]').get_by_text("Vendors", exact=True)
    if top.count():
        click("Open Vendors from the sidebar.", top)
    else:
        if not sub.first.is_visible():
            click("Open Admin Options in the sidebar.", menu(page).get_by_text("Admin Options", exact=True))
            settle(page, 600)
        click("Open Vendors under Admin Options in the sidebar.", sub)
    page.locator("thead th").first.wait_for(timeout=60_000)
    settle(page, 2500)


def open_vendor_page(page, cid: str, side: str, role: str, user: str, vid: str, vname: str, record: bool = True) -> None:
    open_vendors(page, cid, side, role, user, record=record)
    page.get_by_placeholder("Search by name...").first.fill(vname)
    settle(page, 2500)
    link = page.locator(f'tbody a[href$="/vendors/{vid}"]')
    if record:
        w.step(page, cid, side, role, user, f"Find {vname} by name and open it.", click=link)
    else:
        link.first.click()
    page.wait_for_url(re.compile(rf"/vendors/{re.escape(vid)}"), timeout=30_000)
    page.get_by_role("button", name="Overview", exact=True).first.wait_for(timeout=30_000)
    settle(page, 2500)


def info_item(page, label: str):
    """The Overview card's item: its label <p> and the value <span> beside it."""
    lab = page.locator("main p").filter(has_text=re.compile(rf"^\s*{re.escape(label)}\s*$")).first
    return lab, lab.locator("xpath=following-sibling::span[1]")


# ---------------------------------------------------------------- c5: the tabs
CARD_TITLE = re.compile(r"^\s*Total (Registered|PO/WO|Expense) Vendors\s*$")


def count_card(page) -> tuple[str, int | None, object]:
    """The count card above the Vendors list: (its title, its number or None, the card). Waits out the spinner."""
    # `has=` is resolved inside each candidate div, so the title locator must not start from `main`.
    title = page.get_by_text(CARD_TITLE).first
    card = page.locator("div").filter(has=page.get_by_text(CARD_TITLE)) \
        .filter(has_text=re.compile(r"Vendors\s*[\d,]+\s*$")).last
    for _ in range(20):
        if card.count():
            break
        page.wait_for_timeout(500)
    if not card.count():
        return (title.inner_text().strip() if title.count() else "(no card)"), None, title
    m = re.search(r"([\d,]+)\s*$", card.inner_text().strip())
    return title.inner_text().strip(), (int(m.group(1).replace(",", "")) if m else None), card


def button_count(page, label: str) -> int | None:
    m = re.search(r"(\d[\d,]*)\s*$", view_button(page, label).inner_text().strip())
    return int(m.group(1).replace(",", "")) if m else None


def card_check(page, side: str, role: str, tab_label: str, want_n: int) -> object:
    """After: the card reads "Total <tab label>" with the tab's button count and the DB count (must)."""
    t, n, card = count_card(page)
    b = button_count(page, tab_label)
    w.check("c5", role, f"{tab_label} tab: card \"Total {tab_label}\" {want_n} = its button = DB",
            f"card \"{t}\" {n}, button {b}", t == f"Total {tab_label}" and n == b == want_n)
    return card


def c5_tabs(side: str) -> None:
    env, f = ENVS[side], state[ENVS[side]]
    role, user = user_of("Admin")
    with session(env, user, PW) as (page, _):
        open_vendors(page, "c5", side, role, user)
        labels = view_buttons(page)
        total = shown_total(page)
        if side == "before":
            w.check("c5", role, "tabs: All Vendors, Expense Vendors to clean up", " | ".join(labels),
                    labels == ["All Vendors", "Expense Vendors to clean up"])
            w.check("c5", role, f"All Vendors lists every vendor: {f['total']} (DB)", str(total), total == f["total"])
            t, n, card = count_card(page)
            w.check("c5", role, f"before: the card reads \"Total Registered Vendors\" {f['total']} (every vendor)",
                    f"\"{t}\" {n}", t == "Total Registered Vendors" and n == f["total"], "info")
            w.step(page, "c5", side, role, user, f"Before: one list, All Vendors ({total} rows), and the clean-up tab.",
                   pins=[pin(view_group(page), "Before: All Vendors + Expense Vendors to clean up.", "info"),
                         pin(card, f"Before: \"{t}\" {n}, every vendor.", "info")])
            return
        want = [f"PO/WO Vendors {f['po_wo']}", f"Expense Vendors {f['expense']}", "Expense Vendors to clean up"]
        w.check("c5", role, "tabs: " + " | ".join(want) + " (counts from DB)", " | ".join(labels), labels == want)
        w.check("c5", role, f"PO/WO Vendors table total = {f['po_wo']} (DB vendor_type != Expense Vendor)", str(total),
                total == f["po_wo"])
        types = {r.get("Type") for r in rows(page) if r.get("Type")}
        w.check("c5", role, "PO/WO Vendors page 1 shows no Expense Vendor row", ", ".join(sorted(t for t in types if t)),
                EXPENSE not in types)
        nchecks = len(w.data["checks"])
        card = card_check(page, side, role, "PO/WO Vendors", f["po_wo"])
        card_ok = w.data["checks"][nchecks]["ok"]
        pins = [pin(view_button(page, "PO/WO Vendors"), f"PO/WO Vendors {f['po_wo']} = DB count of non-Expense vendors.", "info"),
                pin(card, f"Card: {w.data['checks'][nchecks]['seen']}; DB {f['po_wo']}.", "info" if card_ok else "must")]
        w.step(page, "c5", side, role, user, "After: PO/WO Vendors opens first, its count beside the label and on the card.",
               click=view_button(page, "Expense Vendors"), pins=pins)
        settle(page, 3000)
        h = heads(page)
        etotal = shown_total(page)
        w.check("c5", role, "Expense Vendors has no Type column", " | ".join(h), "Type" not in h)
        w.check("c5", role, f"Expense Vendors table total = {f['expense']} (DB)", str(etotal), etotal == f["expense"])
        w.check("c5", role, "the URL keeps ?tab=expense", page.url, "tab=expense" in page.url)
        nchecks = len(w.data["checks"])
        ecard = card_check(page, side, role, "Expense Vendors", f["expense"])
        ecard_ok = w.data["checks"][nchecks]["ok"]
        w.step(page, "c5", side, role, user, f"Expense Vendors: {etotal} rows, no Type column, ?tab=expense in the URL; "
               "the card follows the tab.",
               pins=[pin(ecard, f"Card: {w.data['checks'][nchecks]['seen']}; DB {f['expense']}.", "info" if ecard_ok else "must"),
                     pin(page.locator("thead tr").first, "No Type column on the Expense tab.", "info")])
        page.reload()
        page.locator("thead th").first.wait_for(timeout=60_000)
        settle(page, 3000)
        w.check("c5", role, "a refresh stays on Expense Vendors", pressed(page), pressed(page).startswith("Expense Vendors ")
                and "clean" not in pressed(page))
        w.step(page, "c5", side, role, user, "After a browser refresh: still on Expense Vendors.",
               pins=[pin(view_button(page, "Expense Vendors"), "Still the open tab after refresh.", "info")])


def c5_roles(side: str) -> None:
    env = ENVS[side]
    for key in ("Accountant", "Procurement"):
        role, user = user_of(key)
        with session(env, user, PW) as (page, _):
            open_vendors(page, "c5", side, role, user)
            labels = view_buttons(page)
            has_clean = "Expense Vendors to clean up" in labels
            want = key == "Accountant"
            w.check("c5", role, f"\"Expense Vendors to clean up\" {'shown' if want else 'not shown'}",
                    " | ".join(labels) or "(no tab row)", has_clean == want)
            if side == "after":
                w.check("c5", role, "PO/WO Vendors and Expense Vendors tabs shown",
                        " | ".join(labels), any(l.startswith("PO/WO Vendors") for l in labels)
                        and any(re.match(r"Expense Vendors \d", l) for l in labels))
            w.step(page, "c5", side, role, user, f"{role}: the Vendors tabs.",
                   pins=[pin(view_group(page) if view_group(page).count() else page.locator("main").first,
                             f"{'Has' if has_clean else 'No'} \"Expense Vendors to clean up\".", "info")])
            if side == "after" and key == "Procurement":
                page.goto(re.sub(r"\?.*$", "", page.url) + "?tab=cleanup")  # setup: a typed link
                page.locator("thead th").first.wait_for(timeout=60_000)
                settle(page, 3000)
                p = pressed(page)
                w.check("c5", role, "a typed ?tab=cleanup opens PO/WO Vendors", p or "(none pressed)",
                        p.startswith("PO/WO Vendors"))
                w.step(page, "c5", side, role, user, "Typed /vendors?tab=cleanup: PO/WO Vendors opens instead.",
                       pins=[pin(view_button(page, "PO/WO Vendors"), "Opened for a typed ?tab=cleanup.", "info")])


# ---------------------------------------------------------------- c6: Type filter and search
def type_funnel(page):
    return head(page, "Type").locator("svg").first


def c6_filter_search(side: str) -> None:
    if side == "before":
        return
    env, f = ENVS[side], state[ENVS[side]]
    role, user = user_of("Admin")
    with session(env, user, PW) as (page, _):
        open_vendors(page, "c6", side, role, user, record=False)
        w.step(page, "c6", side, role, user, "PO/WO Vendors: open the Type filter.", click=type_funnel(page))
        settle(page, 1000)
        opts = [re.sub(r"\s*\(\d+\)$", "", o.strip()) for o in page.locator("[cmdk-item]").all_inner_texts()]
        opts = [o for o in opts if o and not re.match(r"^(Clear|Select all)", o, re.I)]
        w.check("c6", role, "Type filter offers exactly " + ", ".join(PO_WO_TYPES), ", ".join(opts),
                sorted(opts) == sorted(PO_WO_TYPES))
        svc = page.locator("[cmdk-item]").filter(has_text=re.compile(r"^\s*Service\s*(\(\d+\))?\s*$")).first
        w.step(page, "c6", side, role, user, "The Type filter's list: pick Service.", click=svc,
               pins=[pin(page.locator("[cmdk-list]").first, "Fixed list, no Expense Vendor.", "info")])
        page.keyboard.press("Escape")
        settle(page, 3000)
        total = shown_total(page)
        types = {r.get("Type") for r in rows(page) if r.get("Type")}
        w.check("c6", role, f"Type = Service: total {f['service']} (DB)", str(total), total == f["service"])
        w.check("c6", role, "Type = Service: every row on page 1 is Service", ", ".join(sorted(t for t in types if t)),
                types <= {"Service"})
        w.step(page, "c6", side, role, user, f"Type = Service: {total} vendors.",
               pins=[pin(head(page, "Type"), f"{total} Service vendors; DB {f['service']}.", "info")])

    pair, ec = f.get("pair"), f.get("expense_code")
    with session(env, user, PW) as (page, _):
        open_vendors(page, "c6", side, role, user, record=False)
        if pair:
            search_field(page, "Vendor Code", pair["code"])
            hrefs = sorted(r["__href"].rsplit("/", 1)[-1] for r in rows(page) if r.get("__href"))
            want = sorted(v["name"] for v in pair["vendors"])
            w.check("c6", role, f"Vendor Code search {pair['code']}: exactly {want} (DB)", json.dumps(hrefs), hrefs == want)
            w.step(page, "c6", side, role, user, f"Search by Vendor Code {pair['code']}: its {len(want)} vendors.",
                   pins=[pin(page.locator("tbody").first, f"Shared code: {', '.join(want)}.", "info")])
        else:
            w.check("c6", role, "a shared code of ordinary vendors to search", "none in DB", False)
        if not ec:
            w.check("c6", role, "an Expense Vendor code to search", "none in DB", False)
        if ec:
            search_field(page, "Vendor Code", ec["code"])
            n_po = shown_total(page)
            w.check("c6", role, f"Expense Vendor's code {ec['code']} on PO/WO Vendors: 0 rows", str(n_po), n_po == 0)
            w.step(page, "c6", side, role, user, f"PO/WO Vendors, Vendor Code {ec['code']} (an Expense Vendor's): none.",
                   click=view_button(page, "Expense Vendors"),
                   pins=[pin(page.locator("main input[placeholder^='Search']").first, "An Expense Vendor's code.", "info")])
            settle(page, 3000)
            search_field(page, "Vendor Code", ec["code"])
            hrefs = sorted(r["__href"].rsplit("/", 1)[-1] for r in rows(page) if r.get("__href"))
            w.check("c6", role, f"the same code on Expense Vendors: {ec['vendor']['name']}", json.dumps(hrefs),
                    hrefs == [ec["vendor"]["name"]])
            w.step(page, "c6", side, role, user, f"Expense Vendors, Vendor Code {ec['code']}: found here.",
                   pins=[pin(page.locator("tbody").first, f"{ec['vendor']['name']} found on its own tab.", "info")])


# ---------------------------------------------------------------- c7: column and Export
def c7_column_export(side: str) -> None:
    if side == "before":
        return
    env, f = ENVS[side], state[ENVS[side]]
    role, user = user_of("Admin")
    with session(env, user, PW) as (page, _):
        open_vendors(page, "c7", side, role, user, record=False)
        h = heads(page)
        ok = "Vendor Code" in h and "Nickname" in h and h.index("Vendor Code") == h.index("Nickname") + 1
        w.check("c7", role, "Vendor Code column right after Nickname", " | ".join(h), ok)
        rs = rows(page)[:12]
        ids = [r["__href"].rsplit("/", 1)[-1] for r in rs if r.get("__href")]
        dbc = db(env, "c7_codes", CODES_OF_SQL, json.dumps({"ids": ids}))["by_id"]
        bad = [(i, r.get("Vendor Code"), dbc.get(i)) for i, r in zip(ids, rs) if (r.get("Vendor Code") or "") != (dbc.get(i) or "--")]
        w.check("c7", role, f"first {len(ids)} rows: Vendor Code = DB (-- when blank)", json.dumps(bad) if bad else "all equal",
                not bad)
        w.step(page, "c7", side, role, user, "PO/WO Vendors: Vendor Code column after Nickname; then Export.",
               pins=[pin(head(page, "Vendor Code"), "Vendor Code after Nickname; first rows = DB.", "info")])
        exp_ids = set(f["expense_ids"])
        for tab in ("po_wo", "expense"):
            if tab == "expense":
                view_button(page, "Expense Vendors").click()
                settle(page, 3000)
            total = shown_total(page)
            hdr, body, dest = export_csv(page, side, tab)
            idcol = next((c for c in hdr if c.strip().lower() in ("vendor id", "id", "name")), None)
            got = [r[idcol] for r in body] if idcol else []
            wrong = [i for i in got if (i in exp_ids) != (tab == "expense")]
            w.check("c7", role, f"{tab} Export: header has Vendor Code", " | ".join(hdr), "Vendor Code" in hdr)
            w.check("c7", role, f"{tab} Export: {total} rows = the tab's total", str(len(body)), len(body) == total)
            w.check("c7", role, f"{tab} Export: only that tab's vendors (by Vendor ID)",
                    f"{len(wrong)} from the other tab" + (f" e.g. {wrong[:3]}" if wrong else "") + (f"; ID column {idcol!r}" if idcol else "; no ID column"),
                    bool(idcol) and not wrong)
            # 272b54120: the headers are the column labels, never the raw field names.
            want = ["Vendor ID", "Vendor Name"] + (["Type"] if tab == "po_wo" else []) + ["Status", "Created On", "Vendor Code"]
            raw_names = ["name", "vendor_name", "vendor_type", "vendor_status", "creation"]
            missing = [c for c in want if c not in hdr]
            raw = [c for c in raw_names if c in hdr]
            hdr_ok = not missing and not raw
            w.check("c7", role, f"{tab} Export header: " + ", ".join(want) + "; none of " + ", ".join(raw_names),
                    " | ".join(hdr) + (f" (missing {missing})" if missing else "") + (f" (raw {raw})" if raw else ""), hdr_ok)
            pins = [pin(page.get_by_role("button", name="Export", exact=True),
                        f"{len(body)} rows; header: " + ", ".join(hdr[:6]) + ("…" if len(hdr) > 6 else ""),
                        "info" if hdr_ok else "must")]
            if raw:
                pins.append(pin(head(page, "Vendor Name"), "Export headers still hold raw field names: " + ", ".join(raw), "must"))
            label = "PO/WO Vendors" if tab == "po_wo" else "Expense Vendors"
            w.step(page, "c7", side, role, user, f"{label}: Export wrote {len(body)} rows ({dest.name}), its header the "
                   "column labels.", pins=pins)


# ---------------------------------------------------------------- c3: Overview
def c3_overview(side: str) -> None:
    env, f = ENVS[side], state[ENVS[side]]
    role, user = user_of("Admin")
    for which in ("with_gst", "no_gst"):
        v = f[which]
        with session(env, user, PW) as (page, _):
            open_vendor_page(page, "c3", side, role, user, v["name"], v["vendor_name"], record=which == "with_gst")
            lab, val = info_item(page, "Vendor Code")
            gst_lab, _gv = info_item(page, "GST Number")
            if side == "before":
                w.check("c3", role, f"{v['name']}: no Vendor Code item", "item shown" if lab.count() else "none",
                        lab.count() == 0)
                if which == "with_gst":
                    w.step(page, "c3", side, role, user, f"Before: {v['vendor_name']}'s Overview has no Vendor Code.",
                           pins=[pin(gst_lab, "GST Number, with no Vendor Code beside it.", "info")])
                continue
            seen = val.inner_text().strip() if lab.count() else "(no item)"
            want = v.get("vendor_code") or "--"
            w.check("c3", role, f"{v['name']} ({'GSTIN ' + v['vendor_gst'] if v['vendor_gst'] else 'no GSTIN'}): Vendor Code {want} (DB)",
                    seen, seen == want)
            beside = page.evaluate("""() => { const ps = [...document.querySelectorAll('main p')];
                const g = ps.find(p => p.innerText.trim() === 'GST Number'), c = ps.find(p => p.innerText.trim() === 'Vendor Code');
                if (!g || !c) return null; const a = g.getBoundingClientRect(), b = c.getBoundingClientRect();
                return {same_row: Math.abs(a.top - b.top) < 4, right: b.left > a.left}; }""")
            w.check("c3", role, "Vendor Code beside GST Number (same row, to its right)", json.dumps(beside),
                    bool(beside) and beside["same_row"] and beside["right"])
            w.step(page, "c3", side, role, user, f"{v['vendor_name']}: Vendor Code {seen} beside GST Number.",
                   pins=[pin(val, f"DB: {want}.", "info")])


# ---------------------------------------------------------------- c0: users see the records (DB)
def c0_users(side: str) -> None:
    env = ENVS[side]
    seen = state.get(f"sees_{env}") or {}
    want_walk = len(state[a.after]["walk_ids"]) if state[a.after].get("walk_ids") else None
    for key, u in state["users"].items():
        got = (seen.get("seen") or {}).get(u["email"], {})
        w.check("c0", u["role"], f"{side}: sees every vendor ({seen.get('total')})", str(got.get("vendors")),
                got.get("vendors") == seen.get("total"))
        if want_walk is not None:
            w.check("c0", u["role"], f"{side}: sees the {want_walk} vendors the walk opens by id",
                    str(got.get("walk_vendors")), got.get("walk_vendors") == want_walk)


# ---------------------------------------------------------------- c4: backfill (DB)
def c4_backfill(side: str) -> None:
    f = state[ENVS[side]]
    if side == "before":
        w.check("c4", "DB", "before env: no vendor_code column (patch not run)", str(f["has_code"]), not f["has_code"])
        return
    b = f["backfill"]
    w.check("c4", "DB", f"every vendor with a 15-character GSTIN ({b['gstin15']}) has the code the walk's own rule gives "
            f"(not the app's function; e.g. {', '.join(x['gstin'] + ' -> ' + str(x['walk_rule']) for x in b.get('sample', [])[:2])})",
            f"{len(b['gstin15_wrong'])} wrong" + (f": {b['gstin15_wrong'][:5]}" if b["gstin15_wrong"] else ""),
            not b["gstin15_wrong"])
    w.check("c4", "DB", f"every other vendor ({b['others']}) is blank",
            f"{len(b['others_not_blank'])} not blank", not b["others_not_blank"])
    w.check("c4", "DB", "vendors with a GSTIN that is not 15 characters (they get no code)", str(b["others_with_gst"]),
            True, "info")
    names = "; ".join(f"{s['code']}: " + ", ".join(f"{v['name']} ({v['vendor_name']})" for v in s["vendors"]) for s in f["shared"])
    w.check("c4", "DB", "shared codes exist and both holders keep the code (allowed, not unique)", names or "none",
            bool(f["shared"]), "should")
    dummy = [s["code"] for s in f["shared"] if s["code"].split("-")[2] in ("0000", "9999")]
    if dummy:
        w.check("c4", "DB", "shared codes from placeholder GSTINs (PAN digits 0000 / 9999, like the form's example "
                "22AAAAA0000A1Z5): data to clean, not a code fault", ", ".join(dummy), False, "info")
    if b["test_vendors"]:
        w.check("c4", "DB", "walk vendors (_Test VC) from trial runs are in these counts", str(b["test_vendors"]), True, "info")


# ---------------------------------------------------------------- c8: Reports > Vendors
def c8_reports_vendors(side: str) -> None:
    env, f = ENVS[side], state[ENVS[side]]
    role, user = user_of("Admin")
    with session(env, user, PW) as (page, _):
        sidebar_ready(page)
        w.step(page, "c8", side, role, user, "Open Reports from the sidebar.", click=menu(page).get_by_text("Reports", exact=True))
        settle(page, 2500)
        w.step(page, "c8", side, role, user, "Open the Vendors report tab.",
               click=page.locator("main").get_by_role("button", name="Vendors", exact=True))
        page.locator("thead th").first.wait_for(timeout=120_000)
        page.locator("tbody tr").nth(2).wait_for(timeout=120_000)
        settle(page, 3000)
        h = heads(page)
        opts = search_options(page)
        if side == "before":
            w.check("c8", role, "no Vendor Code column", " | ".join(h), "Vendor Code" not in h)
            w.check("c8", role, "no Vendor Code search option", ", ".join(opts), "Vendor Code" not in opts)
            w.step(page, "c8", side, role, user, "Before: Vendor Name, then Type; no Vendor Code.",
                   pins=[pin(head(page, "Vendor Name"), "No Vendor Code column after it.", "info")])
            return
        w.check("c8", role, "Vendor Code column right after Vendor Name", " | ".join(h),
                "Vendor Code" in h and h.index("Vendor Code") == h.index("Vendor Name") + 1)
        w.check("c8", role, "search options include Vendor Code", ", ".join(opts), "Vendor Code" in opts)
        rs = rows(page)[:10]
        names = [r.get("Vendor Name") for r in rs]
        by_name = db(env, "c8_codes", CODES_OF_SQL, json.dumps({"names": names}))["by_name"]
        bad = [(r.get("Vendor Name"), r.get("Vendor Code")) for r in rs
               if (r.get("Vendor Code") or "") not in [c or "--" for c in by_name.get(r.get("Vendor Name"), [])]]
        w.check("c8", role, f"first {len(rs)} rows: Vendor Code = DB (by vendor name, -- when blank)",
                json.dumps(bad) if bad else "all equal", not bad)
        w.step(page, "c8", side, role, user, "After: Vendor Code after Vendor Name.",
               pins=[pin(head(page, "Vendor Code"), "First rows match the DB.", "info")])
        pair = f.get("pair")
        if pair:
            search_field(page, "Vendor Code", pair["code"])
            rs = rows(page)
            got = sorted(r.get("Vendor Name") or "" for r in rs if r.get("Vendor Code"))
            want = sorted(v["vendor_name"] for v in pair["vendors"])
            w.check("c8", role, f"search Vendor Code {pair['code']}: {want} (DB)", json.dumps(got), got == want)
            w.step(page, "c8", side, role, user, f"Search by Vendor Code {pair['code']}: the shared pair; then Export.",
                   pins=[pin(page.locator("tbody").first, f"{len(want)} vendors share {pair['code']}.", "info")])
        hdr, body, dest = export_csv(page, side, "reports-vendors")
        w.check("c8", role, "Export header: Vendor Code right after Vendor Name", " | ".join(hdr),
                "Vendor Code" in hdr and hdr.index("Vendor Code") == hdr.index("Vendor Name") + 1)
        if pair:
            codes = {r.get("Vendor Code") for r in body}
            w.check("c8", role, f"Export rows ({len(body)}) carry Vendor Code; the pair's code is in them", str(len(body)),
                    pair["code"] in codes)


# ---------------------------------------------------------------- c9: Audit View
def date_box(page):
    return page.locator("button").filter(has_text=re.compile(r"^(Pick a date range|ALL|FY \d\d-\d\d|.*\d{4}.*)$")).first


def av_tab(page, name: str):
    return page.get_by_role("tab", name=re.compile(rf"^{name}")).first


def funnel(page, name: str):
    return head(page, name).locator("div.cursor-pointer").first


def c9_audit(side: str) -> None:
    env, f = ENVS[side], state[ENVS[side]]
    role, user = user_of("Admin")
    au = f.get("audit")
    rng = f.get("range") or state[a.after].get("range")
    if not rng:
        w.check("c9", role, "a preset range with a vendor on every tab (picked from the DB)", "none found", False)
        return
    preset = rng["label"]
    with session(env, user, PW) as (page, _):
        sidebar_ready(page)
        w.step(page, "c9", side, role, user, "Open Reports from the sidebar.", click=menu(page).get_by_text("Reports", exact=True))
        settle(page, 2500)
        w.step(page, "c9", side, role, user, "Open the Audit View report tab.",
               click=page.locator("main").get_by_role("button", name="Audit View", exact=True))
        settle(page, 2500)
        w.step(page, "c9", side, role, user, f"Open the date box, pick {preset} ({rng['from']} to {rng['to']}, "
               "picked from the DB as the range with a vendor on every tab), then Escape.", click=date_box(page))
        settle(page, 600)
        page.get_by_role("button", name=preset, exact=True).click()
        settle(page, 800)
        page.keyboard.press("Escape")
        settle(page, 4000)
        shown = date_box(page).inner_text().strip()
        w.check("c9", role, f"the date box shows the picked range {preset}", shown, preset in shown)
        for tab in ("Orders", "Invoices", "Payments"):
            key = tab.lower()
            av_tab(page, tab).click()
            page.locator("thead th").first.wait_for(timeout=120_000)
            settle(page, 4000)
            h = heads(page)
            if side == "before":
                w.check("c9", role, f"{tab}: no Vendor Code column", " | ".join(h), "Vendor Code" not in h)
                w.step(page, "c9", side, role, user, f"Before, {tab}: Project, then Vendor; no Vendor Code.",
                       pins=[pin(head(page, "Vendor"), "No Vendor Code before Vendor.", "info")])
                continue
            w.check("c9", role, f"{tab}: Vendor Code right before Vendor", " | ".join(h),
                    "Vendor Code" in h and h.index("Vendor Code") + 1 == h.index("Vendor"))
            if key == "orders" and f.get("range_totals"):
                n_all = shown_total(page)
                w.check("c9", role, f"Orders over {preset}: {f['range_totals']['orders']} rows (DB), so the range is the one picked",
                        str(n_all), n_all == f["range_totals"]["orders"])
            rs = [r for r in rows(page) if r.get("Vendor")][:15]
            names = sorted({r["Vendor"] for r in rs if r["Vendor"] not in ("—", "-", "")})
            by_name = db(env, f"c9_{key}_codes", CODES_OF_SQL, json.dumps({"names": names}))["by_name"] if names else {}
            bad = []
            for r in rs:
                v = r["Vendor"]
                allowed = [c or "—" for c in by_name.get(v, [])] if v not in ("—", "-", "") else ["—"]
                if r.get("Vendor Code") not in allowed:
                    bad.append((v, r.get("Vendor Code"), allowed))
            w.check("c9", role, f"{tab}: first {len(rs)} rows' Vendor Code = the vendor's (DB), — when blank",
                    json.dumps(bad)[:400] if bad else "all equal", not bad)
            w.step(page, "c9", side, role, user, f"{tab}: Vendor Code right before Vendor; open its filter.",
                   click=funnel(page, "Vendor Code"), pins=[pin(head(page, "Vendor Code"), "Values match the DB.", "info")])
            settle(page, 1000)
            opts = [o.strip() for o in page.locator("[cmdk-item]").all_inner_texts()]
            has_na = any(re.match(r"^N/A \(\d+\)$", o) for o in opts)
            if key != "orders":
                w.check("c9", role, f"{tab}: the filter offers N/A", ", ".join(opts[:6]) + ("…" if len(opts) > 6 else ""), has_na)
            else:
                w.check("c9", role, f"{tab}: the filter lists codes (N/A only if a row has none)",
                        ", ".join(opts[:6]) + ("…" if len(opts) > 6 else ""), len(opts) > 1)
            if not au:
                w.check("c9", role, "a vendor with rows on every tab to filter by", "none in DB", False)
                page.keyboard.press("Escape")
                continue
            page.locator("[cmdk-input]").first.fill(au["vendor_code"]) if page.locator("[cmdk-input]").count() else None
            settle(page, 600)
            opt = page.locator("[cmdk-item]").filter(has_text=re.compile(rf"^{re.escape(au['vendor_code'])} \(\d+\)$")).first
            w.step(page, "c9", side, role, user, f"{tab}: tick {au['vendor_code']} ({au['vendor_name']}).", click=opt,
                   pins=[pin(page.locator("[cmdk-list]").first, "Codes and N/A.", "info")])
            page.keyboard.press("Escape")
            settle(page, 2000)
            n = shown_total(page)
            vs = {r.get("Vendor") for r in rows(page) if r.get("Vendor")}
            w.check("c9", role, f"{tab}, Vendor Code = {au['vendor_code']}: {au['counts'][key]} rows (DB)", str(n),
                    n == au["counts"][key])
            w.check("c9", role, f"{tab}, Vendor Code = {au['vendor_code']}: every row is {au['vendor_name']}",
                    json.dumps(sorted(x for x in vs if x)), vs <= {au["vendor_name"]})
            # Export on every tab (Orders, Invoices, Payments), with the code filter on.
            hdr, body, dest = export_csv(page, side, f"audit-{key}")
            w.check("c9", role, f"{tab} Export: Vendor Code right before Vendor", " | ".join(hdr),
                    "Vendor Code" in hdr and "Vendor" in hdr and hdr.index("Vendor Code") + 1 == hdr.index("Vendor"))
            w.check("c9", role, f"{tab} Export with the filter: {au['counts'][key]} rows of {au['vendor_code']}",
                    f"{len(body)} rows, codes {sorted({str(r.get('Vendor Code')) for r in body})}",
                    len(body) == au["counts"][key] and {r.get("Vendor Code") for r in body} == {au["vendor_code"]})
            w.step(page, "c9", side, role, user, f"{tab}: filtered to {au['vendor_code']}: {n} rows.",
                   pins=[pin(head(page, "Vendor Code"), f"DB: {au['counts'][key]} rows.", "info")])
            # Clear the filter: open it again and untick.
            funnel(page, "Vendor Code").click()
            settle(page, 600)
            page.locator("[cmdk-item]").filter(has_text=re.compile(rf"^{re.escape(au['vendor_code'])} \(\d+\)$")).first.click()
            page.keyboard.press("Escape")
            settle(page, 1500)
            box = page.get_by_placeholder(re.compile(r"^Search by", re.I)).first
            box.fill(au["vendor_code"])
            settle(page, 2500)
            n2 = shown_total(page)
            vs2 = {r.get("Vendor Code") for r in rows(page)}
            w.check("c9", role, f"{tab}: search {au['vendor_code']} finds its {au['counts'][key]} rows (DB)",
                    f"{n2} rows, codes {sorted(x for x in vs2 if x)[:5]}", n2 == au["counts"][key])
            w.step(page, "c9", side, role, user, f"{tab}: the search box with {au['vendor_code']}: {n2} rows.",
                   pins=[pin(box, f"DB: {au['counts'][key]} rows of this code.", "info" if n2 == au["counts"][key] else "must")])
            box.fill("")
            settle(page, 2000)
            if key in ("invoices", "payments") and f["npe"][key]:
                funnel(page, "Type").click()
                settle(page, 600)
                npe = page.locator("[cmdk-item]").filter(has_text=re.compile(r"^Non-Project Expense \(\d+\)$")).first
                npe.click()
                page.keyboard.press("Escape")
                settle(page, 2000)
                codes = {r.get("Vendor Code") for r in rows(page) if r.get("Vendor Code")}
                w.check("c9", role, f"{tab}: Non-Project Expense rows show — for Vendor Code", json.dumps(sorted(c for c in codes if c is not None)),
                        codes == {"—"})
                w.step(page, "c9", side, role, user, f"{tab}, Type = Non-Project Expense: Vendor Code —.",
                       pins=[pin(head(page, "Vendor Code"), "— on every non-project expense row.", "info")])
                funnel(page, "Type").click()
                settle(page, 600)
                page.locator("[cmdk-item]").filter(has_text=re.compile(r"^Non-Project Expense \(\d+\)$")).first.click()
                page.keyboard.press("Escape")
                settle(page, 1500)


# ---------------------------------------------------------------- c1 c2: Add / Edit Vendor
CH = string.digits + string.ascii_uppercase


def check_digit(base14: str) -> str:
    """= services/vendor_gstin.gstin_check_digit (pure; copied so the walk need not import the app)."""
    factor, total = 2, 0
    for ch in reversed(base14):
        prod = CH.index(ch) * factor
        total += prod // 36 + prod % 36
        factor = 1 if factor == 2 else 2
    return CH[(36 - total % 36) % 36]


def gstin(state_code: str, pan: str) -> str:
    base = f"{state_code}{pan}1Z"
    return base + check_digit(base)


def rule(g: str) -> str:
    return f"{g[5]}-{g[0:2]}-{g[7:11]}-{g[12]}"


def fresh_pans(env: str, n: int) -> list[str]:
    """PANs with holder type C (Company: 2% TDS, nothing locked) that no vendor holds, nor their GSTINs."""
    for _ in range(5):
        pans = ["".join(random.choices("QWXYZ", k=3)) + "C" + random.choice("QWXYZ")
                + "".join(random.choices(string.digits, k=4)) + random.choice("QWXYZ") for _ in range(n)]
        gsts = [gstin(s, p) for p in pans for s in ("29", "27")]
        held = db(env, "free_ids", FREE_IDS_SQL, json.dumps(pans), json.dumps(gsts))
        if not held["pans_held"] and not held["gsts_held"] and len(set(pans)) == n:
            return pans
    raise RuntimeError("no free PAN found in 5 tries")


def form_has_vendor_code(scope) -> bool:
    return scope.get_by_text(re.compile(r"Vendor\s*Code", re.I)).count() > 0


def add_vendor(page, side: str, role: str, user: str, vtype: str, name: str, pan: str, gst: str | None, pincode: str,
               record: bool) -> None:
    open_vendors(page, "c1", side, role, user, record=False)
    add = page.get_by_role("button", name=re.compile(r"Add New Vendor|New Vendor"))
    if record:
        w.step(page, "c1", side, role, user, "Vendors: Add New Vendor.", click=add)
    else:
        add.first.click()
    page.wait_for_url(re.compile(r"/vendors/new-vendor"), timeout=30_000)
    settle(page, 1500)
    page.locator("main").get_by_role("combobox").first.click()
    page.get_by_role("option", name=vtype, exact=True).click()
    settle(page, 800)
    form = page.locator("form").first
    page.locator("#vendorShopName").fill(name)
    page.get_by_placeholder("enter person name...").fill("Walk Contact Person")
    if gst:
        page.get_by_placeholder("enter gst...").fill(gst)
    page.get_by_placeholder("enter pan...").fill(pan)
    page.get_by_placeholder("Building name, floor").fill("4 Walk Test Road")
    page.get_by_placeholder("6 digit PIN").fill(pincode)
    settle(page, 2000)
    page.get_by_placeholder("Contact No", exact=True).fill("98765" + "".join(random.choices(string.digits, k=5)))
    page.locator("#payee_account_name").fill(name)
    acct = "7" + "".join(random.choices(string.digits, k=13))
    page.locator("#payee_account_number").fill(acct)
    page.locator("#payee_confirm_account_number").fill(acct)
    page.locator("#payee_ifsc").fill(IFSC)
    settle(page, 4000)
    w.check("c2", role, f"Add Vendor ({vtype}) form: no Vendor Code field", "shown" if form_has_vendor_code(form) else "none",
            not form_has_vendor_code(form))
    submit = form.get_by_role("button", name=re.compile(r"^(Submit|Promote)$")).last
    if record:
        w.step(page, "c2", side, role, user,
               f"Add Vendor ({vtype}) {name}: GSTIN {gst or '(none)'}, PAN {pan}; the form has no Vendor Code field.",
               pins=[pin(page.get_by_placeholder("enter gst..."), f"GSTIN {gst or 'left blank'}; no Vendor Code field.", "info")])
    w.step(page, "c1", side, role, user, f"Add Vendor ({vtype}) {name}: bank details filled; Submit.", click=submit)
    page.wait_for_url(re.compile(r"/vendors(\?|$)"), timeout=60_000)
    settle(page, 2500)


def check_page_code(page, side: str, role: str, user: str, vid: str, name: str, want: str, label: str) -> None:
    lab, val = info_item(page, "Vendor Code")
    seen = val.inner_text().strip() if lab.count() else "(no item)"
    w.check("c1", role, f"{label}: the vendor page shows Vendor Code {want}", seen, seen == want)
    w.step(page, "c1", side, role, user, f"{label}: {name} ({vid}) shows Vendor Code {seen}.",
           pins=[pin(val if lab.count() else page.locator("main").first, f"Rule: {want}.", "info" if seen == want else "must")])


def edit_gst(page, side: str, role: str, user: str, gst: str | None, caption: str) -> None:
    w.step(page, "c1", side, role, user, caption, click=page.get_by_role("button", name="Edit Vendor Details"))
    settle(page, 1500)
    sheet = page.get_by_role("dialog")
    w.check("c2", role, "Edit Vendor form: no Vendor Code field", "shown" if form_has_vendor_code(sheet) else "none",
            not form_has_vendor_code(sheet))
    box = sheet.get_by_placeholder("enter gst...")
    box.fill(gst or "")
    box.blur()
    settle(page, 800)
    w.step(page, "c2", side, role, user, f"Edit Vendor: GSTIN {gst or 'cleared'}; the form has no Vendor Code field.",
           pins=[pin(box, f"GSTIN {gst or 'cleared'}; no Vendor Code field.", "info")])
    w.step(page, "c1", side, role, user, "Edit Vendor: Update.", click=sheet.get_by_role("button", name="Update"))
    page.get_by_role("dialog").wait_for(state="detached", timeout=30_000)
    settle(page, 2500)


def c1_save(side: str) -> None:
    env, f = ENVS[side], state[ENVS[side]]
    role, user = user_of("Admin")
    tag = "".join(random.choices(string.ascii_uppercase, k=4))
    pans = fresh_pans(env, 2)
    m_name, s_name = f"_Test VC Material {tag}", f"_Test VC Service {tag}"
    m_gst = gstin("29", pans[0])
    with session(env, user, PW) as (page, _):
        before_n = db(env, "c1_po_wo_before", PO_WO_COUNT_SQL)["po_wo"] if side == "after" else None
        add_vendor(page, side, role, user, "Material", m_name, pans[0], m_gst, f["pincode"], record=True)
        row = db(env, "c1_material", VENDOR_ROW_SQL, m_name)
        if not row:
            w.check("c1", role, f"Add Vendor saved {m_name}", "no such vendor in the DB", False)
            return
        if side == "after":
            # 4626668e9: Add Vendor refreshes the counts, so the PO/WO card and button go up by 1.
            after_n = db(env, "c1_po_wo_after", PO_WO_COUNT_SQL)["po_wo"]
            t0, n0, _c = count_card(page)
            b0 = button_count(page, "PO/WO Vendors")
            w.check("c5", role, f"right after Submit (back on Vendors): PO/WO card and button {before_n} + 1",
                    f"card \"{t0}\" {n0}, button {b0}", n0 == b0 == before_n + 1, "should")
            open_vendors(page, "c5", side, role, user, record=False)
            nchecks = len(w.data["checks"])
            card = card_check(page, side, role, "PO/WO Vendors", before_n + 1)
            w.check("c5", role, f"reopened Vendors after Add Vendor: PO/WO went from {before_n} to {before_n + 1} "
                    f"(DB now {after_n})", w.data["checks"][nchecks]["seen"],
                    w.data["checks"][nchecks]["ok"] and after_n == before_n + 1)
            w.step(page, "c5", side, role, user, f"Vendors reopened after adding {m_name}: PO/WO card and button "
                   f"{before_n} -> {before_n + 1}.",
                   pins=[pin(card, f"{w.data['checks'][nchecks]['seen']}; was {before_n}.",
                             "info" if w.data["checks"][-1]["ok"] else "must"),
                         pin(view_button(page, "PO/WO Vendors"), "Button went up by 1 too.", "info")])
        if side == "after":
            w.check("c1", role, f"DB: {row['name']} vendor_code = {rule(m_gst)} (rule on {m_gst})", str(row.get("vendor_code")),
                    row.get("vendor_code") == rule(m_gst))
        open_vendor_page(page, "c1", side, role, user, row["name"], m_name, record=False)
        if side == "before":
            lab, _v = info_item(page, "Vendor Code")
            any_code = page.locator("main").get_by_text(re.compile(r"Vendor Code", re.I)).count()
            w.check("c1", role, "before: the new vendor's page shows no Vendor Code anywhere",
                    f"{any_code} mention(s)", any_code == 0)
            w.step(page, "c1", side, role, user, f"Before: {m_name}'s page has no Vendor Code.",
                   click=page.get_by_role("button", name="Edit Vendor Details"),
                   pins=[pin(info_item(page, "GST Number")[0], f"GSTIN {m_gst}; no Vendor Code item.", "info")])
            settle(page, 1500)
            sheet = page.get_by_role("dialog")
            w.check("c2", role, "before: Edit Vendor form has no Vendor Code field",
                    "shown" if form_has_vendor_code(sheet) else "none", not form_has_vendor_code(sheet))
            w.step(page, "c2", side, role, user, "Before: Edit Vendor (closed without saving): no Vendor Code field.",
                   pins=[pin(sheet.get_by_placeholder("enter gst..."), "GST field; no Vendor Code field.", "info")])
            page.keyboard.press("Escape")
            return
        check_page_code(page, side, role, user, row["name"], m_name, rule(m_gst), "Add (Material, with GSTIN)")

    with session(env, user, PW) as (page, _):
        add_vendor(page, side, role, user, "Service", s_name, pans[1], None, f["pincode"], record=False)
        row = db(env, "c1_service", VENDOR_ROW_SQL, s_name)
        if not row:
            w.check("c1", role, f"Add Vendor saved {s_name}", "no such vendor in the DB", False)
            return
        vid = row["name"]
        w.check("c1", role, f"DB: {vid} (no GSTIN) vendor_code blank", str(row.get("vendor_code")), not row.get("vendor_code"))
        open_vendor_page(page, "c1", side, role, user, vid, s_name, record=False)
        check_page_code(page, side, role, user, vid, s_name, "--", "Add (Service, no GSTIN)")
        steps = [(gstin("29", pans[1]), "add a GSTIN"), (gstin("27", pans[1]), "change it to another state"), (None, "clear it")]
        for gst, what in steps:
            edit_gst(page, side, role, user, gst, f"{s_name}: Edit Vendor Details to {what}.")
            row = db(env, f"c1_edit_{what.split()[0]}", VENDOR_ROW_SQL, s_name)
            want = rule(gst) if gst else None
            w.check("c1", role, f"Edit ({what}): DB vendor_gst {gst or 'blank'}, vendor_code {want or 'blank'}",
                    f"{row.get('vendor_gst')} / {row.get('vendor_code')}",
                    (row.get("vendor_gst") or None) == gst and (row.get("vendor_code") or None) == want)
            check_page_code(page, side, role, user, vid, s_name, want or "--", f"Edit ({what})")


# ---------------------------------------------------------------- run
PLAN = [("c0", c0_users), ("c4", c4_backfill), ("c5", c5_tabs), ("c5", c5_roles), ("c6", c6_filter_search), ("c7", c7_column_export),
        ("c3", c3_overview), ("c8", c8_reports_vendors), ("c9", c9_audit), ("c1", c1_save)]


def guarded(cid: str, fn, side: str) -> None:
    steps, checks = len(w.data["steps"]), len(w.data["checks"])
    try:
        fn(side)
    except Exception as e:
        traceback.print_exc()
        w.data["errors"].append({"fn": fn.__name__, "args": [side], "change": cid,
                                 "error": f"{type(e).__name__}: {str(e).splitlines()[0][:200]}",
                                 "steps_kept": len(w.data["steps"]) - steps, "checks_kept": len(w.data["checks"]) - checks})
    w.save()


def finish() -> None:
    by_fn = {"c1_save": ["c1", "c2"]}
    for c in w.data["changes"]:
        if not any(x["change"] == c["id"] for x in w.data["steps"] + w.data["checks"]):
            if not any(c["id"] in by_fn.get(e["fn"], [e["change"]]) for e in w.data["errors"]):
                w.status(c["id"], "not_walked", "the walk recorded nothing for it")
                continue
        bad = [k for k in w.data["checks"] if k["change"] == c["id"] and not k["ok"] and k["kind"] == "must"]
        musts = [p for s in w.data["steps"] if s["change"] == c["id"] for p in s["pins"] if p["kind"] == "must"]
        errs = [e for e in w.data["errors"] if c["id"] in by_fn.get(e["fn"], [e["change"]])]
        w.status(c["id"], "failed" if bad or musts or errs else "seen",
                 "; ".join([f"{k['role']}: expected {k['expect']}, saw {k['seen']}" for k in bad]
                           + [f"walk stopped in {e['fn']}({', '.join(e['args'])}): {e['error']}" for e in errs]))


if __name__ == "__main__":
    if not state.get("users") or "setup" in a.only:
        setup()
    for side in ("before", "after"):
        for cid, fn in PLAN:
            if not a.only or fn.__name__ in a.only:
                guarded(cid, fn, side)
    finish()
    print(w.save())
    for c in w.data["changes"]:
        print(c["id"], c["status"], c["reason"][:300])
    print(json.dumps(w.data["errors"], indent=1))
