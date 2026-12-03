"""Walk branch feat/hr-lead-parity ("HR Lead has everything HR Executive has") on its env and on an env of develop,
before vs after. The branch has no PR.

    python3 .claude/skills/pr-walk/bin/walk_branch_hr_lead_parity.py <out dir> --after <env> --before <env> \
        --admin <admin email> --hr-exec <HR Executive email> --control <a non-user-admin email> [--password <pw>]

Run it from the checkout root with both envs served. `--admin` is an enabled Admin-profile user the app does not
lock, `--hr-exec` an HR Executive the app does not lock, `--control` a user of a profile that is not a user admin
(a Project Manager with a project). The HR Lead is picked by query on each env: the first enabled user holding the
"Nirmaan HR Lead Profile"; when there is none, the Admin switches the first free Project Manager (enabled, with a
project, holding no asset, and not one of the three users above) to HR Lead on the Users page, once, as setup.

The page header names the branch's own commit (the newest one that is not a `chore(pr-walk)` commit) and its parent.

The writes of claim 3 land only on users the walk creates: one made-up user per run (a fresh example.com email), whose
role profile, project permission and password the HR Lead then changes. Every figure is read from the env's DB by
`DB_SCRIPT`; records are picked by query, never by a fixed id. Every walk password is set on the env DB only.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
VERIFY = ROOT / ".claude/skills/verify/bin"
sys.path.insert(0, str(VERIFY))
sys.path.insert(0, str(HERE))
from drive import session  # noqa: E402
from record import Walk, pin  # noqa: E402

DEVENV = str(ROOT / "scripts/devenv/devenv.sh")
HR_LEAD_PROFILE = "Nirmaan HR Lead Profile"
HR_EXEC_PROFILE = "Nirmaan HR Executive Profile"
MENU = '[data-sidebar="menu-button"]'
ADMIN, LEAD, EXEC, CTRL = "Admin", "HR Lead", "HR Executive", "Project Manager (control)"
TOAST = "li[role=status], [data-sonner-toast], ol > li[data-state=open]"

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--after", required=True)
ap.add_argument("--before", required=True)
ap.add_argument("--admin", required=True)
ap.add_argument("--hr-exec", required=True)
ap.add_argument("--control", required=True)
ap.add_argument("--password", default="WalkPw-HrLead")
a = ap.parse_args()
out = Path(a.out)


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True).stdout.strip()


# The branch's own commit: the newest one that is not this walk's (`chore(pr-walk)`); the branch is that one commit
# on develop, so its parent is the base.
HEAD = git("log", "-1", "--format=%h", "--abbrev=9", "--fixed-strings", "--invert-grep", "--grep=chore(pr-walk)", "HEAD")
BASE = git("rev-parse", "--short=9", f"{HEAD}^")
STAMP = time.strftime("%m%d%H%M%S")

w = Walk(out, pr={"number": "feat/hr-lead-parity", "title": "feat(roles): give HR Lead everything HR Executive has",
                  "url": "", "author": "", "head": HEAD, "base": BASE},
         envs={"after": a.after, "before": a.before},
         data_note="a test copy of the production backup of 2026-11-28 00:30")

w.change("c0", "0 · Setup: an HR Lead to walk as",
         "The data has no HR Lead user. The Admin switches one free Project Manager to the HR Lead profile on the "
         "Users page (Actions › Edit User), on each env. On the after env the switch must give the user System "
         "Manager through the profile.")
w.change("c1", "1 · HR dashboard for HR Lead",
         "HR Lead's dashboard shows the HR dashboard, as HR Executive's does (before: blank). HR Executive's dashboard "
         "is the same on both sides.")
w.change("c2", "2 · Sidebar: Users and Assets",
         "HR Lead's sidebar has Users and Assets (before: Assets only, no Users). HR Executive's is unchanged.")
w.change("c3", "3 · Users page: HR Lead is a user admin",
         "As HR Lead: /users opens with the list and role-count pills matching the DB; another user's profile opens "
         "with Edit; Add New User creates a user; changing a user's role profile, adding and removing a project "
         "permission and resetting a password all save with no permission error. Before: Access Denied, and the "
         "server refuses create_user. A Project Manager gets Access Denied on both sides.")
w.change("c4", "4 · Rose badge",
         "An HR Lead's badge is rose on the Users list and on a profile (before: grey, the unknown-role fallback), "
         "unlike HR Executive's lime and Project Lead's amber. The Role filter is recorded, not claimed: it is built "
         "from the data, so it lists \"Nirmaan HR Lead Profile\" on both sides once a user holds that profile.")
w.change("c5", "5 · Expenses, Approved tab: no empty Actions column",
         "As HR Lead, Project and Non Project Expenses on the Approved tab show no Actions column, as for HR "
         "Executive (before: HR Lead got the empty column).")
w.change("c6", "6 · TDS requests: every project (no visible change)",
         "As HR Lead the TDS request list shows every project's requests and its tab counts equal the DB, on both "
         "sides (an unlisted role already fell through to full access).")
w.change("c7", "7 · System Manager",
         "DB: the HR Lead's roles include System Manager after, not before. Screen: what Desk /app/user shows the HR "
         "Lead on each side (no writes).")


# ---------------------------------------------------------------- DB side

DB_SCRIPT = r'''
import json, sys
import frappe

mode = sys.argv[1]
LEAD, EXEC = "Nirmaan HR Lead Profile", "Nirmaan HR Executive Profile"


def roles_of(user):
    return sorted(frappe.get_roles(user)) if frappe.db.exists("User", user) else []


def tds_counts():
    rows = frappe.db.sql("""select tds_request_id,
        sum(case when tds_status in ('Pending','New') or tds_status is null or tds_status = '' then 1 else 0 end) p,
        sum(case when tds_status = 'Approved' then 1 else 0 end) a,
        sum(case when tds_status = 'Rejected' then 1 else 0 end) r
        from "tabProject TDS Item List" where docstatus != 2 group by tds_request_id""", as_dict=True)
    return {"pending": sum(1 for x in rows if x.p), "approved": sum(1 for x in rows if x.a),
            "rejected": sum(1 for x in rows if x.r), "all": len(rows),
            "projects": len({p for p in frappe.db.sql_list("""select distinct tdsi_project_id
                from "tabProject TDS Item List" where docstatus != 2""")})}


if mode == "facts":
    leads = frappe.get_all("User", {"role_profile_name": LEAD, "enabled": 1}, pluck="name", order_by="name")
    held = set(frappe.db.sql_list('select distinct asset_assigned_to from "tabAsset Management"'))
    free_pm = [u for u in frappe.db.sql_list("""select nu.name from "tabNirmaan Users" nu join "tabUser" u
        on u.name = nu.name where u.enabled = 1 and nu.role_profile = 'Nirmaan Project Manager Profile'
        and nu.has_project = 'true' order by nu.name""") if u not in held and u not in sys.argv[2:]]
    counts = {r[0]: r[1] for r in frappe.db.sql("""select role_profile, count(*) from "tabNirmaan Users"
        where coalesce(role_profile, '') != '' group by role_profile""")}
    print("JSON " + json.dumps({
        "profile_roles": {p: sorted(frappe.get_all("Has Role", {"parent": p, "parenttype": "Role Profile"},
                                                   pluck="role")) for p in (LEAD, EXEC)},
        "leads": {u: roles_of(u) for u in leads},
        "execs": {u: roles_of(u) for u in frappe.get_all("User", {"role_profile_name": EXEC, "enabled": 1},
                                                          pluck="name", order_by="name")},
        "lead_pick": leads[0] if leads else (free_pm[0] if free_pm else None),
        "lead_pick_is_lead": bool(leads),
        "role_counts": counts, "nirmaan_users": frappe.db.count("Nirmaan Users"),
        "approved_project_expenses": frappe.db.count("Project Expenses", {"status": "Approved"}),
        "approved_non_project_expenses": frappe.db.count("Non Project Expenses", {"status": "Approved"}),
        "tds": tds_counts(),
    }, default=str))
elif mode == "projects":
    # The Assign dialog lists the projects the VIEWER can read (Won only, not yet assigned to the target): a viewer
    # with project User Permissions of their own sees only those.
    viewer, target = sys.argv[2], sys.argv[3]
    frappe.set_user(viewer)
    seen = frappe.get_list("Projects", filters={"tendering_status": "Won"}, fields=["name", "project_name"],
                           order_by="creation desc", limit=0)
    total = len(frappe.get_list("Projects", pluck="name", limit=0))
    frappe.set_user("Administrator")
    names = [p.project_name for p in seen]
    held = set(frappe.get_all("User Permission", {"user": target, "allow": "Projects"}, pluck="for_value"))
    pick = next((p for p in seen if p.project_name and names.count(p.project_name) == 1 and p.name not in held), None)
    print("JSON " + json.dumps({"pick": pick, "visible_won": len(seen), "visible_all": total,
                                "all_projects": frappe.db.count("Projects"),
                                "viewer_permissions": frappe.db.count("User Permission",
                                                                      {"user": viewer, "allow": "Projects"})}))
elif mode == "user":
    email = sys.argv[2]
    u = frappe.db.get_value("User", email, ["name", "enabled", "role_profile_name", "first_name", "last_name",
                                             "last_reset_password_key_generated_on"], as_dict=True)
    nu = frappe.db.get_value("Nirmaan Users", email, ["name", "role_profile", "full_name"], as_dict=True)
    print("JSON " + json.dumps({"user": u, "nirmaan_user": nu, "roles": roles_of(email),
                                "project_permissions": sorted(frappe.get_all("User Permission",
                                    {"user": email, "allow": "Projects"}, pluck="for_value"))}, default=str))
'''


def db(task: str, mode: str, *args: str, tag: str = "") -> dict:
    """Run DB_SCRIPT on the env; keep the script and its output under the walk's db/ folder."""
    d = out / "db"
    d.mkdir(exist_ok=True)
    src = d / "walk_db.py"
    src.write_text(DB_SCRIPT)
    res = subprocess.run([DEVENV, "script", task, str(src), mode, *args], capture_output=True, text=True, timeout=600)
    (d / f"{task}-{mode}{'-' + tag if tag else ''}.txt").write_text(res.stdout + res.stderr)
    line = next((ln for ln in res.stdout.splitlines() if ln.startswith("JSON ")), None)
    if line is None:
        raise RuntimeError(f"walk_db.py {mode} on {task} printed no JSON:\n{res.stdout[-800:]}\n{res.stderr[-800:]}")
    return json.loads(line[5:])


def devenv(*args: str) -> str:
    res = subprocess.run([DEVENV, *args], capture_output=True, text=True, timeout=600)
    if res.returncode:
        sys.exit(f"devenv {' '.join(args[:3])} failed:\n{(res.stdout + res.stderr)[-800:]}")
    return res.stdout


# ---------------------------------------------------------------- screen helpers

def settle(page, ms: int = 2500) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def menu_item(page, label: str):
    return page.locator(MENU).get_by_text(label, exact=True).first


def sub_item(page, label: str):
    return page.locator('[data-sidebar="menu-sub"]').get_by_text(label, exact=True).first


def sidebar_labels(page) -> list[str]:
    menu = page.locator(MENU)
    menu.get_by_text("Dashboard", exact=True).wait_for(timeout=30_000)
    last = -1
    for _ in range(40):
        if menu.count() == last and last > 1:
            break
        last = menu.count()
        page.wait_for_timeout(750)
    labels = [menu.nth(i).inner_text().strip() for i in range(menu.count())]
    return [label for label in labels if "\n" not in label and "@" not in label]


def toasts(page) -> list[str]:
    page.wait_for_timeout(1500)
    return [t.replace("\n", " ").strip() for t in page.locator(TOAST).all_inner_texts() if t.strip()]


def bad_toast(texts: list[str]) -> bool:
    return any(re.search(r"error|fail|permission|not permitted|insufficient", t, re.I) for t in texts)


def base(page) -> str:
    return re.match(r"https?://[^/]+", page.url).group(0)


def denied(page) -> bool:
    return page.get_by_text("Access Denied", exact=True).count() > 0


def badge_classes(badge) -> str:
    return badge.evaluate("e => e.className || ''")


def hue(cls: str) -> str:
    m = re.search(r"\bbg-(red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|"
                  r"pink|rose|gray|slate|zinc|neutral|stone)-\d+", cls)
    return m.group(1) if m else "?"


def react_select_pick(page, scope, text: str) -> None:
    """Type into the react-select inside `scope` and take the first option that contains `text`."""
    inp = scope.locator("input[role=combobox]").first
    inp.click()
    inp.fill(text)
    page.wait_for_timeout(800)
    opt = page.locator("[class*=option]").filter(has_text=re.compile(re.escape(text), re.I)).first
    opt.click()
    page.wait_for_timeout(400)


def open_users_as_admin(page, c, cid: str) -> None:
    if not sub_item(page, "Users").is_visible():
        w.step(page, cid, c["side"], c["role"], c["user"], "Open Admin Options.", click=menu_item(page, "Admin Options"))
        page.wait_for_timeout(600)
    w.step(page, cid, c["side"], c["role"], c["user"], "Admin Options › Users.", click=sub_item(page, "Users"))
    settle(page)


def search_row(page, email: str):
    box = page.locator("main input[placeholder^='Search']").first
    box.wait_for(timeout=30_000)
    box.fill(email)
    settle(page)
    row = page.get_by_role("row").filter(has_text=email).first
    row.wait_for(timeout=30_000)
    return row


def edit_role_profile(page, c, cid: str, label: str, caption: str) -> list[str]:
    """On an open profile: Actions › Edit User, set Role Profile to `label`, Update User. Returns the toasts."""
    w.step(page, cid, c["side"], c["role"], c["user"], "Open Actions.",
           click=page.get_by_role("button", name=re.compile("Actions")).first)
    w.step(page, cid, c["side"], c["role"], c["user"], "Edit User.",
           click=page.get_by_role("menuitem", name=re.compile("Edit User")).first)
    dlg = page.locator("[role=dialog]").filter(has_text="Edit User").first
    dlg.wait_for(timeout=15_000)
    field = dlg.get_by_text("Role Profile", exact=False).first.locator("xpath=ancestor::div[contains(@class,'space-y')][1]")
    react_select_pick(page, field, label)
    w.step(page, cid, c["side"], c["role"], c["user"], caption,
           click=dlg.get_by_role("button", name="Update User"),
           pins=[pin(field, f"Role Profile set to {label}.", "info")])
    seen = toasts(page)
    settle(page, 1500)
    if dlg.is_visible():
        page.keyboard.press("Escape")
    return seen


# ---------------------------------------------------------------- the screens

def s_setup(page, c) -> dict:
    """c0: make the picked user an HR Lead through the Users page (only when the env has none)."""
    pick = c["db"]["lead_pick"]
    open_users_as_admin(page, c, "c0")
    row = search_row(page, pick)
    w.step(page, "c0", c["side"], c["role"], c["user"], "Search the free Project Manager picked for HR Lead; open them.",
           click=row.get_by_role("link").first)
    page.wait_for_url(re.compile(rf"/users/{re.escape(pick)}$"))
    settle(page)
    t = edit_role_profile(page, c, "c0", "HR Lead", "Role Profile → HR Lead. Update User.")
    w.check("c0", ADMIN, f"{c['side']}: the role change saves with no error toast", "; ".join(t) or "no toast",
            not bad_toast(t))
    return {"toasts": t}


def s_dashboard(page, c) -> dict:
    settle(page, 4000)
    heading = page.get_by_text("HR Dashboard", exact=True)
    has = heading.count() > 0
    text = page.locator("main").inner_text().strip()
    f = {"hr_dashboard": has, "main_chars": len(text)}
    want = c["side"] == "after" or c["role"] == EXEC
    pins = [pin(heading if has else page.locator("main"),
                "HR Dashboard." if has else f"No HR Dashboard: the page body holds {len(text)} characters.",
                "info" if has == want else "must")]
    w.step(page, "c1", c["side"], c["role"], c["user"], "The landing page after login.", pins=pins)
    w.check("c1", c["role"], f"{c['side']}: HR Dashboard shows = {want}", f"shows: {has}", has == want)
    if not want:  # the claim is a blank page, not only a missing heading
        w.check("c1", c["role"], f"{c['side']}: the dashboard is blank (no text in main)",
                f"{len(text)} characters: {text[:120]!r}", len(text) == 0)
    if has:
        m = re.search(r"Total Users\s*\n+\s*([\d,]+)", text)
        f["total_users"] = int(m.group(1).replace(",", "")) if m else None
        w.check("c1", c["role"], f"{c['side']}: Total Users = DB Nirmaan Users ({c['db']['nirmaan_users']})",
                str(f["total_users"]), f["total_users"] == c["db"]["nirmaan_users"])
    return f


def s_sidebar(page, c) -> dict:
    labels = sidebar_labels(page)
    users, assets = "Users" in labels, "Assets" in labels
    want_users = c["role"] == EXEC or c["side"] == "after"
    pins = []
    if assets:
        pins.append(pin(menu_item(page, "Assets"), "Assets.", "info"))
    pins.append(pin(menu_item(page, "Users") if users else page.locator('[data-sidebar="sidebar"]').first,
                    "Users." if users else "No Users item.", "info" if users == want_users else "must"))
    w.step(page, "c2", c["side"], c["role"], c["user"], f"The sidebar: {', '.join(labels)}.", pins=pins)
    w.check("c2", c["role"], f"{c['side']}: Users in the sidebar = {want_users}", str(users), users == want_users)
    w.check("c2", c["role"], f"{c['side']}: Assets in the sidebar", str(assets), assets)
    return {"labels": labels}


def s_users_lead(page, c) -> dict:
    """c3 + c4 as the HR Lead."""
    side, role, user, d = c["side"], c["role"], c["user"], c["db"]
    f: dict = {}
    if side == "before":
        page.goto(base(page) + "/users")
        settle(page)
        f["list_denied"] = denied(page)
        w.step(page, "c3", side, role, user, "/users typed in (there is no sidebar item).",
               pins=[pin(page.get_by_text("Access Denied", exact=True) if f["list_denied"] else page.locator("main"),
                         "Access Denied." if f["list_denied"] else "The list opened.",
                         "info" if f["list_denied"] else "must")])
        w.check("c3", role, "before: /users shows Access Denied", str(f["list_denied"]), f["list_denied"])
        page.goto(base(page) + f"/users/{a.control}")
        settle(page)
        f["profile_denied"] = denied(page)
        w.step(page, "c3", side, role, user, "Another user's profile, typed in.",
               pins=[pin(page.get_by_text("Access Denied", exact=True) if f["profile_denied"] else page.locator("main"),
                         "Access Denied." if f["profile_denied"] else "The profile opened.",
                         "info" if f["profile_denied"] else "must")])
        w.check("c3", role, "before: /users/<another user> shows Access Denied", str(f["profile_denied"]),
                f["profile_denied"])
        probe = f"walk.hrlead.refused.{STAMP}@example.com"
        res = page.evaluate("""async (email) => {
            const r = await fetch('/api/method/nirmaan_stack.api.users.create_user', {method: 'POST',
              headers: {'Content-Type': 'application/json', 'X-Frappe-CSRF-Token': window.csrf_token || ''},
              body: JSON.stringify({first_name: 'Walk', last_name: 'Refused', email, mobile_no: '9000000000',
                                    role_profile_name: 'Nirmaan Accountant Profile'})});
            const j = await r.json().catch(() => ({}));
            let msg = '';
            try { msg = JSON.parse(JSON.parse(j._server_messages)[0]).message } catch (e) {}
            return {status: r.status, exc_type: j.exc_type || '', message: msg};
        }""", probe)
        f["create_user_api"] = res
        made = db(c["task"], "user", probe, tag="refused")
        w.check("c3", role, "before: the server refuses create_user for HR Lead (no User row made)",
                f"HTTP {res['status']} {res['exc_type']}: {res['message'][:160]}; User row: {bool(made['user'])}",
                res["status"] >= 400 and not made["user"])
        return f

    # after: Users from the sidebar
    w.step(page, "c3", side, role, user, "Users, from the sidebar.", click=menu_item(page, "Users"))
    settle(page, 3000)
    f["list_denied"] = denied(page)
    pills = page.locator("main .rounded-full.border").filter(has_text=re.compile(r"\d+$"))
    shown = {}
    for t in pills.all_inner_texts():
        m = re.match(r"^(.*?)\s+(\d+)$", t.strip().replace("\n", " "))
        if m:
            shown[m.group(1).strip()] = int(m.group(2))
    want = {re.sub(r"^Nirmaan | Profile$", "", k): v for k, v in d["role_counts"].items() if v > 0}
    f["pills"] = shown
    ok = shown == want
    w.step(page, "c3", side, role, user, f"The Users list with {len(shown)} role pills.",
           pins=[pin(pills.first if pills.count() else page.locator("main"),
                     "Pills = the DB's counts per role profile." if ok else
                     f"Pills differ from the DB: {json.dumps({k: (shown.get(k), want.get(k)) for k in set(shown) | set(want) if shown.get(k) != want.get(k)})}",
                     "info" if ok else "must")])
    w.check("c3", role, "after: /users opens (no Access Denied)", str(not f["list_denied"]), not f["list_denied"])
    w.check("c3", role, "after: role pills = DB Nirmaan Users per role profile", json.dumps(shown), ok)

    # c4 from the list: the HR Lead's own row and the HR Executive's row
    row = search_row(page, user)
    b = row.locator("span.rounded-full.border").first
    f["lead_list_hue"] = hue(badge_classes(b))
    w.step(page, "c4", side, role, user, "Users, searched for the HR Lead.",
           pins=[pin(b, f"HR Lead badge: {f['lead_list_hue']}.", "info" if f["lead_list_hue"] == "rose" else "must")])
    w.check("c4", role, "after: the HR Lead's list badge is rose", f["lead_list_hue"], f["lead_list_hue"] == "rose")

    # c3: another user's profile, with Edit
    row = search_row(page, a.control)
    w.step(page, "c3", side, role, user, "Search another user (the Project Manager); open the profile.",
           click=row.get_by_role("link").first)
    page.wait_for_url(re.compile(rf"/users/{re.escape(a.control)}$"))
    settle(page, 3000)
    f["profile_denied"] = denied(page)
    w.step(page, "c3", side, role, user, "Their profile. Open Actions.",
           click=page.get_by_role("button", name=re.compile("Actions")).first)
    items = page.get_by_role("menuitem").all_inner_texts()
    f["profile_actions"] = [i.strip() for i in items]
    w.step(page, "c3", side, role, user, f"Actions: {', '.join(f['profile_actions'])}.",
           pins=[pin(page.get_by_role("menuitem", name=re.compile("Edit User")).first, "Edit User.", "info")])
    w.check("c3", role, "after: another user's profile opens with Edit User",
            f"denied: {f['profile_denied']}; actions: {f['profile_actions']}",
            not f["profile_denied"] and any("Edit User" in i for i in f["profile_actions"]))
    page.keyboard.press("Escape")

    # c3: Add New User
    email = f"walk.hrlead.{STAMP}@example.com"
    mobile = "9" + STAMP[-9:].rjust(9, "0")
    f["created"] = email
    page.goto(base(page) + "/users")
    settle(page)
    w.step(page, "c3", side, role, user, "Users › Add New User.",
           click=page.get_by_role("button", name=re.compile("Add New User")).first)
    settle(page)
    form = page.locator("main form").first
    form.wait_for(timeout=30_000)
    form.locator("input[placeholder='e.g., John']").fill("Walk")
    form.locator("input[placeholder='e.g., Doe']").fill(f"Probe {STAMP}")
    form.locator("input[type=email]").fill(email)
    form.locator("input[placeholder='e.g., 9876543210']").fill(mobile)
    field = form.get_by_text("Role Profile", exact=False).first.locator("xpath=ancestor::div[contains(@class,'space-y')][1]")
    react_select_pick(page, field, "Accountant")
    submit = form.locator("button[type=submit]").first
    w.step(page, "c3", side, role, user, f"A made-up user, {email}, as Accountant. Submit.", click=submit,
           pins=[pin(form.locator("input[type=email]"), "Fresh made-up email for this run.", "info")])
    t = toasts(page)
    settle(page, 2000)
    made = db(c["task"], "user", email, tag="created")
    f["create_toasts"] = t
    w.step(page, "c3", side, role, user, f"After submit: {('; '.join(t) or 'no toast')[:200]}",
           pins=[pin(page.locator(TOAST).first if page.locator(TOAST).count() else page.locator("main"),
                     "The save's message." if not bad_toast(t) else "An error on save.",
                     "info" if not bad_toast(t) else "must")])
    w.check("c3", role, "after: Add New User saves with no error toast", "; ".join(t) or "no toast", not bad_toast(t))
    w.check("c3", role, "after: the User and Nirmaan Users rows exist, role profile Accountant",
            json.dumps({"user": bool(made["user"]), "nirmaan_user": made["nirmaan_user"]}),
            bool(made["user"]) and bool(made["nirmaan_user"])
            and (made["nirmaan_user"] or {}).get("role_profile") == "Nirmaan Accountant Profile")

    # c3: change its role profile to Project Lead (also c4: the amber badge)
    page.goto(base(page) + "/users")
    settle(page)
    row = search_row(page, email)
    w.step(page, "c3", side, role, user, "Search the made-up user; open the profile.", click=row.get_by_role("link").first)
    page.wait_for_url(re.compile(rf"/users/{re.escape(email)}$"))
    settle(page, 3000)
    t = edit_role_profile(page, c, "c3", "Project Lead", "Role Profile → Project Lead. Update User.")
    after_role = db(c["task"], "user", email, tag="role")
    w.check("c3", role, "after: the role profile change saves with no error toast", "; ".join(t) or "no toast",
            not bad_toast(t))
    w.check("c3", role, "after: the user's role profile is Project Lead and Has Role holds Nirmaan Project Lead",
            f"{(after_role['nirmaan_user'] or {}).get('role_profile')}; roles: {after_role['roles']}",
            (after_role["nirmaan_user"] or {}).get("role_profile") == "Nirmaan Project Lead Profile"
            and "Nirmaan Project Lead" in after_role["roles"])
    settle(page, 2000)
    b = page.locator("main span.rounded-full.border").filter(has_text="Project Lead").first
    f["pl_profile_hue"] = hue(badge_classes(b)) if b.count() else "missing"
    w.step(page, "c4", side, role, user, "The made-up user's profile, now Project Lead.",
           pins=[pin(b if b.count() else page.locator("main"), f"Project Lead badge: {f['pl_profile_hue']}.",
                     "info" if f["pl_profile_hue"] == "amber" else "must")])
    w.check("c4", role, "after: a Project Lead's profile badge is amber", f["pl_profile_hue"],
            f["pl_profile_hue"] == "amber")

    # c3: add and remove one project permission
    vis = db(c["task"], "projects", user, email, tag="visible")
    proj = vis["pick"]
    f["projects_visible"] = vis
    pins = []
    if vis["visible_all"] < vis["all_projects"]:
        pins.append(pin(page.get_by_role("tab", name=re.compile("^Projects")),
                        f"The HR Lead reads {vis['visible_all']} of {vis['all_projects']} projects: their own "
                        f"{vis['viewer_permissions']} project permission(s) limit what the Assign dialog offers.",
                        "info", "seen"))
    w.step(page, "c3", side, role, user, "The Projects tab.", click=page.get_by_role("tab", name=re.compile("^Projects")),
           pins=pins)
    settle(page)
    if proj is None:
        raise RuntimeError(f"no Won project the HR Lead can read and the user lacks: {vis}")
    w.step(page, "c3", side, role, user, "Assign Project.",
           click=page.get_by_role("button", name=re.compile("Assign")).first)
    dlg = page.locator("[role=dialog]").first
    dlg.wait_for(timeout=15_000)
    react_select_pick(page, dlg, proj["project_name"])
    w.step(page, "c3", side, role, user, f"Pick {proj['project_name']}. Assign.",
           click=dlg.get_by_role("button", name="Assign", exact=True))
    t = toasts(page)
    settle(page, 2000)
    perm = db(c["task"], "user", email, tag="assigned")
    w.check("c3", role, "after: assigning a project saves with no error toast", "; ".join(t) or "no toast",
            not bad_toast(t))
    w.check("c3", role, f"after: a User Permission row for {proj['name']} exists",
            ", ".join(perm["project_permissions"]) or "none", proj["name"] in perm["project_permissions"])
    card = page.locator("main").locator("div.group").filter(has_text=proj["project_name"]).first
    trash = card.locator("button:has(svg[class*=trash])").first
    w.step(page, "c3", side, role, user, "The project card. Remove project access.", click=trash)
    dlg = page.locator("[role=dialog]").first
    dlg.wait_for(timeout=15_000)
    w.step(page, "c3", side, role, user, "Confirm: Remove Access.",
           click=dlg.get_by_role("button", name=re.compile("Remove Access")))
    t = toasts(page)
    settle(page, 2000)
    perm = db(c["task"], "user", email, tag="removed")
    w.check("c3", role, "after: removing the project saves with no error toast", "; ".join(t) or "no toast",
            not bad_toast(t))
    w.check("c3", role, f"after: the User Permission row for {proj['name']} is gone",
            ", ".join(perm["project_permissions"]) or "none", proj["name"] not in perm["project_permissions"])

    # c3: reset password
    w.step(page, "c3", side, role, user, "Open Actions.", click=page.get_by_role("button", name=re.compile("Actions")).first)
    w.step(page, "c3", side, role, user, "Reset Password.",
           click=page.get_by_role("menuitem", name=re.compile("Reset Password")).first)
    dlg = page.locator("[role=dialog]").first
    dlg.wait_for(timeout=15_000)
    w.step(page, "c3", side, role, user, "Send Reset Email.", click=dlg.get_by_role("button", name=re.compile("Send Reset Email")))
    t = toasts(page)
    settle(page, 1500)
    reset = db(c["task"], "user", email, tag="reset")
    stamp_after = (reset["user"] or {}).get("last_reset_password_key_generated_on")
    msg = page.locator(TOAST).first if page.locator(TOAST).count() else page.locator("main")
    pins = [pin(msg, "The reset's message.",
                "info" if not re.search(r"permission|not permitted|only", " ".join(t), re.I) else "must")]
    if re.search(r"not sent|email", " ".join(t), re.I) and bad_toast(t):
        pins.append(pin(msg, "The env sends no mail, so the email part fails.", "info", "guess"))
    w.step(page, "c3", side, role, user, f"After Send Reset Email: {('; '.join(t) or 'no toast')[:200]}", pins=pins)
    w.check("c3", role, "after: reset password raises no permission error", "; ".join(t) or "no toast",
            not re.search(r"permission|not permitted|only (admin|user admin)", " ".join(t), re.I))
    w.check("c3", role, "after: a reset key was generated (User.last_reset_password_key_generated_on set)",
            str(stamp_after), bool(stamp_after))
    return f


def s_users_admin(page, c) -> dict:
    """c4 as the Admin on both sides: the HR Lead's and an HR Executive's badges, list and profile, and the filter."""
    side, role, user, d = c["side"], c["role"], c["user"], c["db"]
    lead = c["lead"]
    f: dict = {}
    open_users_as_admin(page, c, "c4")
    row = search_row(page, lead)
    b = row.locator("span.rounded-full.border").first
    f["lead_list_hue"], f["lead_list_label"] = hue(badge_classes(b)), b.inner_text().strip()
    want = "rose" if side == "after" else "gray"
    w.step(page, "c4", side, role, user, f"Users, searched for the HR Lead: badge {f['lead_list_label']!r}, "
           f"{f['lead_list_hue']}.", pins=[pin(b, f"HR Lead badge: {f['lead_list_hue']}.",
                                               "info" if f["lead_list_hue"] == want else "must")])
    w.check("c4", role, f"{side}: the HR Lead's list badge is {want}", f"{f['lead_list_hue']} ({f['lead_list_label']})",
            f["lead_list_hue"] == want)
    w.step(page, "c4", side, role, user, "Open the HR Lead's profile.", click=row.get_by_role("link").first)
    page.wait_for_url(re.compile(rf"/users/{re.escape(lead)}$"))
    settle(page, 3000)
    b = page.locator("main span.rounded-full.border").filter(has_text=f["lead_list_label"]).first
    f["lead_profile_hue"] = hue(badge_classes(b)) if b.count() else "missing"
    w.step(page, "c4", side, role, user, f"The HR Lead's profile: badge {f['lead_profile_hue']}.",
           pins=[pin(b if b.count() else page.locator("main"), f"HR Lead badge: {f['lead_profile_hue']}.",
                     "info" if f["lead_profile_hue"] == want else "must")])
    w.check("c4", role, f"{side}: the HR Lead's profile badge is {want}", f["lead_profile_hue"],
            f["lead_profile_hue"] == want)
    open_users_as_admin(page, c, "c4")
    row = search_row(page, a.hr_exec)
    b = row.locator("span.rounded-full.border").first
    f["exec_list_hue"] = hue(badge_classes(b))
    w.step(page, "c4", side, role, user, f"An HR Executive's badge: {f['exec_list_hue']}.",
           pins=[pin(b, f"HR Executive badge: {f['exec_list_hue']}.", "info" if f["exec_list_hue"] == "lime" else "must")])
    w.check("c4", role, f"{side}: HR Executive's badge is lime, and the HR Lead's differs from it",
            f"exec {f['exec_list_hue']}, lead {f['lead_list_hue']}",
            f["exec_list_hue"] == "lime" and (side == "before" or f["lead_list_hue"] != f["exec_list_hue"]))
    page.locator("main input[placeholder^='Search']").first.fill("")
    settle(page)
    role_th = page.locator("main thead th").filter(has_text=re.compile(r"^\s*Role\s*$")).first
    funnel = role_th.locator("svg").first
    w.step(page, "c4", side, role, user, "Open the Role column's filter.", click=funnel)
    settle(page, 1200)
    pop = page.locator("[data-radix-popper-content-wrapper]").last
    opts = [o.strip() for o in pop.locator("[role=option], label, [cmdk-item]").all_inner_texts() if o.strip()]
    f["filter_options"] = opts
    # Recorded, not claimed: the facet lists the role profiles the data holds, by their full names ("Nirmaan HR Lead
    # Profile (1)"), on both sides alike; ROLE_OPTIONS does not feed it. The setup made an HR Lead on both envs.
    has = any("HR Lead" in o for o in opts)
    target = pop.locator("[role=option], label, [cmdk-item]").filter(has_text="HR Lead").first
    w.step(page, "c4", side, role, user, f"The Role filter: {len(opts)} options; HR Lead {'listed' if has else 'missing'}.",
           pins=[pin(target if has else pop, ("HR Lead, by its full profile name: the filter lists what the data "
                                              "holds, on both sides." if has else "No HR Lead option."), "info")])
    w.check("c4", role, f"{side}: the Role filter lists the data's HR Lead (recorded, the same on both sides)",
            f"listed: {has}; options: {opts}", has, kind="info")
    page.keyboard.press("Escape")
    return f


def s_users_control(page, c) -> dict:
    side, role, user = c["side"], c["role"], c["user"]
    f = {}
    for path, key, cap in (("/users", "list", "/users typed in."),
                           (f"/users/{a.hr_exec}", "profile", "Another user's profile, typed in.")):
        page.goto(base(page) + path)
        settle(page)
        f[key] = denied(page)
        w.step(page, "c3", side, role, user, cap,
               pins=[pin(page.get_by_text("Access Denied", exact=True) if f[key] else page.locator("main"),
                         "Access Denied." if f[key] else "It opened for a role that is not a user admin.",
                         "info" if f[key] else "must")])
        w.check("c3", role, f"{side}: control role gets Access Denied on {path.split('/')[1]}{'/<id>' if key == 'profile' else ''}",
                str(f[key]), f[key])
    return f


EXPENSE_PAGES = (("project", "Project Expenses", "/expense/project"),
                 ("non-project", "Non Project Expenses", "/expense/non-project"))


def s_expenses(page, c) -> dict:
    side, role, user, d = c["side"], c["role"], c["user"], c["db"]
    f: dict = {}
    labels = sidebar_labels(page)
    # Both HR profiles have Expenses on both sides, so a missing item or page is a failure, never a quiet pass.
    w.check("c5", role, f"{side}: Expenses is in the sidebar", ", ".join(labels), "Expenses" in labels)
    if "Expenses" not in labels:
        f["no_sidebar"] = True
        w.step(page, "c5", side, role, user, "No Expenses item in the sidebar.",
               pins=[pin(page.locator('[data-sidebar="sidebar"]').first, "No Expenses item.", "must")])
        return f
    w.step(page, "c5", side, role, user, "Expenses, from the sidebar.", click=menu_item(page, "Expenses"))
    settle(page)
    for key, title, path in EXPENSE_PAGES:
        switch = page.locator("header button, main button").filter(has_text=re.compile(r"^\s*(REQUESTS|PROJECT|NON[- ]PROJECT)",
                                                                                         re.I)).first
        if switch.count():
            w.step(page, "c5", side, role, user, "Open the page switcher.", click=switch)
            page.wait_for_timeout(600)
            item = page.get_by_role("menuitem").filter(has_text=re.compile(rf"^\s*{'Non' if key == 'non-project' else ''}\s*-?\s*Project", re.I))
            item = item.filter(has_not_text=re.compile("Non", re.I)) if key == "project" else item
            if item.count():
                w.step(page, "c5", side, role, user, f"{title}.", click=item.first)
            else:
                page.keyboard.press("Escape")
                page.goto(base(page) + path)
        else:
            page.goto(base(page) + path)
        settle(page, 3000)
        opened = not denied(page) and "/expense" in page.url
        w.check("c5", role, f"{side}: {title} opens", page.url, opened)
        if not opened:
            f[key] = {"opened": False, "url": page.url}
            w.step(page, "c5", side, role, user, f"{title} did not open.", pins=[pin(page.locator("main"), "Not opened.", "must")])
            continue
        tab = page.locator("main").get_by_role("button", name=re.compile(r"^Approved\s+\d+$")).first
        tab.wait_for(timeout=30_000)
        n = int(re.split(r"\s+", tab.inner_text().strip())[-1].replace(",", ""))
        w.step(page, "c5", side, role, user, f"{title}: the Approved tab ({n}).", click=tab)
        settle(page, 2500)
        heads = [h.strip() for h in page.locator("main thead th").all_inner_texts()]
        has = "Actions" in heads
        want = side == "before" and role == LEAD
        th = page.locator("main thead th").filter(has_text=re.compile(r"^\s*Actions\s*$")).first
        w.step(page, "c5", side, role, user, f"{title}, Approved: columns {', '.join(h for h in heads if h)}.",
               pins=[pin(th if has else page.locator("main thead").first,
                         "An Actions column." if has else "No Actions column.",
                         "info" if has == want else "must")])
        dbn = d["approved_project_expenses" if key == "project" else "approved_non_project_expenses"]
        w.check("c5", role, f"{side}: {title} Approved tab has an Actions column = {want}", f"columns: {heads}", has == want)
        w.check("c5", role, f"{side}: {title} Approved count = DB ({dbn})", str(n), n == dbn, kind="nit")
        f[key] = {"opened": True, "actions": has, "approved": n}
    return f


def s_tds(page, c) -> dict:
    side, role, user, d = c["side"], c["role"], c["user"], c["db"]
    labels = sidebar_labels(page)
    via = "sidebar" if "TDS Approval" in labels else "url"
    if via == "sidebar":
        w.step(page, "c6", side, role, user, "TDS Approval, from the sidebar.", click=menu_item(page, "TDS Approval"))
    else:
        page.goto(base(page) + "/tds-approval")
    settle(page, 4000)
    if denied(page) or "/tds-approval" not in page.url:
        w.step(page, "c6", side, role, user, "TDS Approval did not open.", pins=[pin(page.locator("main"), "Not opened.", "must")])
        w.check("c6", role, f"{side}: the TDS request list opens", page.url, False)
        return {"opened": False}
    # A tab's number is shown only when it is above 0 (TDSApprovalList.tsx), so a tab with no number is "hidden", and
    # passes only when the DB count is 0. A tab that is missing altogether is None.
    counts = {}
    for label, key in (("Pending", "pending"), ("Approved", "approved"), ("Rejected", "rejected"), ("All Records", "all")):
        btn = page.locator("main").get_by_role("button", name=re.compile(rf"^{label}(\s+\d+)?$")).first
        txt = btn.inner_text().strip() if btn.count() else ""
        m = re.search(r"(\d+)$", txt)
        counts[key] = int(m.group(1)) if m else ("hidden" if txt else None)
    want = {k: d["tds"][k] for k in ("pending", "approved", "rejected", "all")}
    ok = all(counts[k] == want[k] or (counts[k] == "hidden" and want[k] == 0) for k in want)
    hidden = [k for k in counts if counts[k] == "hidden"]
    note = "" if via == "sidebar" else " Not in this role's sidebar: /tds-approval typed in."
    pins = [pin(page.locator("main").get_by_role("button", name=re.compile(r"^All Records")).first,
                f"DB: {want} over {d['tds']['projects']} projects." if ok else f"Tabs differ from the DB {want}.",
                "info" if ok else "must")]
    pins += [pin(page.locator("main").get_by_role("button", name=re.compile(rf"^{k.capitalize()}")).first,
                 f"No number on {k.capitalize()}: the page hides a tab's count at 0 (DB {want[k]}).", "info")
             for k in hidden if k != "all"]
    w.step(page, "c6", side, role, user, f"TDS Approval tabs: {counts}.{note}", pins=pins)
    w.check("c6", role, f"{side}: TDS tab counts = DB (every project; a hidden number only where the DB says 0)",
            json.dumps(counts), ok)
    return {"opened": True, "via": via, "counts": counts}


def s_desk(page, c) -> dict:
    side, role, user = c["side"], c["role"], c["user"]
    page.goto(base(page) + "/app/user")
    settle(page, 5000)
    body = page.locator("body").inner_text()
    rows = page.locator(".frappe-list .list-row-container")
    n = rows.count()
    disabled = rows.filter(has=page.locator(".indicator-pill", has_text="Disabled")).count()
    add_user = page.locator(".page-actions button.primary-action").filter(has_text=re.compile(r"Add User")).count() > 0
    f = {"url": re.sub(r"^https?://[^/]+", "", page.url), "title": page.title(), "rows": n,
         "rows_disabled": disabled, "add_user": add_user, "user_list": n > 0,
         "not_permitted": bool(re.search(r"not permitted|insufficient permission|no permission", body, re.I))}
    target = page.locator(".page-head, .page-title, .layout-main").first
    pins = [pin(target if target.count() else page.locator("body"),
                ("Desk's User list" + (", with Add User." if add_user else ", with no Add User.")) if n else
                ("Desk refuses the User list." if f["not_permitted"] else "Desk shows no User list."), "info")]
    if n and disabled == n:
        pins.append(pin(rows.first, f"All {n} rows show Disabled: without System Manager the user cannot read "
                                    "`enabled`, so it renders as 0. Older behaviour, not this branch.", "info", "guess"))
    w.step(page, "c7", side, role, user, f"Desk /app/user typed in: {n} rows, {disabled} shown Disabled, "
           f"Add User: {add_user}.", pins=pins)
    return f


VIEWERS = {
    ADMIN: [("setup", s_setup, "c0"), ("users_admin", s_users_admin, "c4")],
    LEAD: [("dashboard", s_dashboard, "c1"), ("sidebar", s_sidebar, "c2"), ("users", s_users_lead, "c3"),
           ("expenses", s_expenses, "c5"), ("tds", s_tds, "c6"), ("desk", s_desk, "c7")],
    EXEC: [("dashboard", s_dashboard, "c1"), ("sidebar", s_sidebar, "c2"), ("expenses", s_expenses, "c5")],
    CTRL: [("users_control", s_users_control, "c3")],
}


# ---------------------------------------------------------------- run

DB = {}
for side, task in (("before", a.before), ("after", a.after)):
    DB[side] = db(task, "facts", a.admin, a.hr_exec, a.control, tag="start")
(out / "db").mkdir(exist_ok=True)
(out / "db" / "facts-start.json").write_text(json.dumps(DB, indent=1))
for side, d in DB.items():
    if not d["lead_pick"]:
        sys.exit(f"{side}: no HR Lead and no free Project Manager to make one")
LEADS = {s: DB[s]["lead_pick"] for s in DB}

w.check("c7", "DB", "after: the HR Lead profile holds System Manager; before: it does not",
        f"after {DB['after']['profile_roles'][HR_LEAD_PROFILE]}; before {DB['before']['profile_roles'][HR_LEAD_PROFILE]}",
        "System Manager" in DB["after"]["profile_roles"][HR_LEAD_PROFILE]
        and "System Manager" not in DB["before"]["profile_roles"][HR_LEAD_PROFILE])
w.check("c7", "DB", "HR Executive profile holds System Manager on both sides",
        f"after {DB['after']['profile_roles'][HR_EXEC_PROFILE]}; before {DB['before']['profile_roles'][HR_EXEC_PROFILE]}",
        all("System Manager" in DB[s]["profile_roles"][HR_EXEC_PROFILE] for s in DB))
for s in DB:
    w.check("c0", "DB", f"{s}: HR Lead users already in the data", ", ".join(DB[s]["leads"]) or "none", True, kind="info")
    for lead, roles in DB[s]["leads"].items():  # existing HR Leads: the fixture's role update must have reached them
        w.check("c7", "DB", f"{s}: existing HR Lead {lead} holds System Manager = {s == 'after'}", ", ".join(roles),
                ("System Manager" in roles) == (s == "after"))

for side, task in (("before", a.before), ("after", a.after)):
    for email in {a.admin, a.hr_exec, a.control, LEADS[side]}:
        devenv("run", task, "set-password", email, a.password)

seen: dict = {}
for side, task in (("before", a.before), ("after", a.after)):
    for role, user in ((ADMIN, a.admin), (LEAD, LEADS[side]), (EXEC, a.hr_exec), (CTRL, a.control)):
        # Re-read the counts each session: the setup's switch and the HR Lead's new user move them.
        # One file per role: "hr-lead", "hr-executive", "project-manager-control" never overwrite each other.
        now = DB[side] if role == ADMIN else db(task, "facts", a.admin, a.hr_exec, a.control,
                                                tag=re.sub(r"\W+", "-", role.lower()).strip("-"))
        ctx = {"side": side, "role": role, "user": user, "task": task, "db": now, "lead": LEADS[side]}
        facts: dict = {}
        with session(task, user, a.password) as (page, _):
            home = page.url
            for name, fn, cid in VIEWERS[role]:
                if name == "setup" and DB[side]["lead_pick_is_lead"]:
                    w.check("c0", ADMIN, f"{side}: an HR Lead already exists ({LEADS[side]}); no switch needed",
                            LEADS[side], True, kind="info")
                    continue
                try:
                    facts[name] = fn(page, ctx)
                except Exception as e:
                    traceback.print_exc()
                    why = f"{type(e).__name__}: {str(e).splitlines()[0][:200]}"
                    facts[name] = {"error": why}
                    w.check(cid, role, f"{side}: the {name} screen walks without an error", why, False)
                    try:
                        w.step(page, cid, side, role, user, f"The walk stopped on {name}: {why}",
                               pins=[pin(page.locator("body"), f"Walk stopped here ({name}): {why}", "must")])
                    except Exception:
                        traceback.print_exc()
                if name == "setup":
                    lead_now = db(task, "user", LEADS[side], tag="setup")
                    want_sm = side == "after"
                    has_sm = "System Manager" in lead_now["roles"]
                    w.check("c0", "DB", f"{side}: {LEADS[side]} is now an HR Lead",
                            str((lead_now["nirmaan_user"] or {}).get("role_profile")),
                            (lead_now["nirmaan_user"] or {}).get("role_profile") == HR_LEAD_PROFILE)
                    w.check("c7", "DB", f"{side}: the HR Lead holds System Manager in Has Role = {want_sm}",
                            ", ".join(lead_now["roles"]), has_sm == want_sm)
                page.goto(home)
                settle(page, 2000)
        seen[(side, role)] = facts

# HR Executive is the same on both sides (c1, c2, c5).
eb, ea = seen.get(("before", EXEC), {}), seen.get(("after", EXEC), {})
for name, cid in (("dashboard", "c1"), ("sidebar", "c2"), ("expenses", "c5")):
    x, y = eb.get(name), ea.get(name)
    if x and y and "error" not in x and "error" not in y:
        x2 = {k: v for k, v in x.items() if k not in ("total_users", "main_chars")}
        y2 = {k: v for k, v in y.items() if k not in ("total_users", "main_chars")}
        if name == "expenses":
            x2 = {k: {kk: vv for kk, vv in v.items() if kk != "approved"} if isinstance(v, dict) else v for k, v in x2.items()}
            y2 = {k: {kk: vv for kk, vv in v.items() if kk != "approved"} if isinstance(v, dict) else v for k, v in y2.items()}
        w.check(cid, EXEC, f"HR Executive's {name} before = after", "same" if x2 == y2 else f"{x2} vs {y2}", x2 == y2)
# HR Lead's sidebar after = HR Executive's sidebar after (exact copy).
la = seen.get(("after", LEAD), {}).get("sidebar", {})
if "labels" in la and "labels" in ea.get("sidebar", {}):
    w.check("c2", LEAD, "after: HR Lead's sidebar = HR Executive's", f"{la['labels']} vs {ea['sidebar']['labels']}",
            la["labels"] == ea["sidebar"]["labels"])
lb = seen.get(("before", LEAD), {}).get("sidebar", {})
if "labels" in lb:
    w.check("c2", LEAD, "before: HR Lead's sidebar has Assets and no Users", ", ".join(lb["labels"]),
            "Assets" in lb["labels"] and "Users" not in lb["labels"])
# c5: when the HR Lead could not open either page on both sides, the claim is not walked.
lead_opened = [seen.get((s, LEAD), {}).get("expenses", {}).get(k, {}).get("opened") for s in ("before", "after")
               for k in ("project", "non-project")]

# c7: the Desk screen, side by side.
desk_b, desk_a = seen.get(("before", LEAD), {}).get("desk"), seen.get(("after", LEAD), {}).get("desk")
if desk_b and desk_a and "error" not in desk_b and "error" not in desk_a:
    w.check("c7", LEAD, "Desk /app/user: before vs after (recorded, no expectation in the claim)",
            f"before: {desk_b['rows']} rows, {desk_b['rows_disabled']} Disabled, Add User {desk_b['add_user']}; "
            f"after: {desk_a['rows']} rows, {desk_a['rows_disabled']} Disabled, Add User {desk_a['add_user']}",
            True, kind="info")

# A change is "failed" on a missed `must`; a missed `should` keeps it "seen" but is named in its reason.
for c in w.data["changes"]:
    if not any(x["change"] == c["id"] for x in w.data["steps"] + w.data["checks"]):
        continue
    missed = [k for k in w.data["checks"] if k["change"] == c["id"] and not k["ok"]]
    bad = [k for k in missed if k["kind"] == "must"]
    shoulds = [k for k in missed if k["kind"] == "should"]
    musts = [p for s in w.data["steps"] if s["change"] == c["id"] for p in s["pins"] if p["kind"] == "must"]
    w.status(c["id"], "failed" if bad or musts else "seen",
             "; ".join(f"{k['role']}: expected {k['expect']}, saw {k['seen']}"
                       + (" (should)" if k["kind"] == "should" else "") for k in bad + shoulds)[:1500])
if not any(lead_opened):
    w.status("c5", "not_walked", "The HR Lead could open neither Project nor Non Project Expenses on either side.")
(out / "seen.json").write_text(json.dumps({f"{s}/{r}": v for (s, r), v in seen.items()}, indent=1, default=str))
print(w.save())
print(", ".join(f"{c['id']} {c['status']}" for c in w.data["changes"]))
