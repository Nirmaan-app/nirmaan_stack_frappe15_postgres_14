#!/usr/bin/env python3
"""Walk the Vendor page's Expense Bills tab and the Expense Vendors listed for cleanup (#1824, spec #1812), as an
Accountant.

    devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
    devenv.sh run <task> set-password walk-accountant@example.com <pw>
    python3 .claude/skills/verify/bin/walk_vendor_expense_bills.py --task <task> --password <pw> [--accountant <email>]

Seeds two made-up Cashbook imports confirmed by the Accountant (`cashbook_bills_seed.py`), then two made-up Expense
Vendors (`vendor_expense_bills_seed.py`): LINKED, which the ONE and LATE spends' bills link, and UNLINKED, which
nothing links.

1. DB: LINKED has the two bills and is not on the cleanup list; UNLINKED has none and is.
2. Sidebar Vendors -> "Expense Vendors to clean up", searched by UNLINKED's name: its row is there, linking its page.
   Searched by LINKED's name: no row.
3. UNLINKED's row -> its Vendor page: no Expense Bills tab.
4. Sidebar Vendors -> "Expense Vendors" tab, searched by LINKED's name -> its row -> its Vendor page -> the Expense Bills tab:
   one row per bill, each with its Expense, total, base, GST, status and a View link to its file.
5. DB: both Vendors still exist (the app deletes none).

Every step asserts the screen and the DB; a miss raises, saves `FAIL.*` and exits 1.
Evidence: `$VERIFY_OUT`, else ~/claude-artifacts/verify/<task>/<UTC time>/.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
from pathlib import Path

from drive import save, session, sidebar

ROOT = Path(__file__).resolve().parents[4]
DEVENV = str(ROOT / "scripts/devenv/devenv.sh")
BIN = ROOT / ".claude/skills/verify/bin"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--accountant", default="walk-accountant@example.com")
a = ap.parse_args()

STAMP = datetime.datetime.now(datetime.timezone.utc).strftime("%m%d%H%M%S")


def expect(ok: bool, what: str) -> None:
    if not ok:
        raise AssertionError(f"MISS: {what}")
    print(f"ok   {what}")


def script(name: str, *args: str) -> str:
    res = subprocess.run([DEVENV, "script", a.task, str(BIN / name), *args], capture_output=True, text=True)
    if res.returncode:
        raise RuntimeError(f"{name} failed:\n{res.stdout[-2000:]}\n{res.stderr[-2000:]}")
    return res.stdout


def answer(stdout: str, tag: str) -> dict:
    return json.loads(next(l for l in stdout.splitlines() if l.startswith(f"{tag} ")).removeprefix(f"{tag} "))


def vendors_db(out: Path, name: str) -> dict:
    got = answer(script("vendor_expense_bills_db.py", linked["name"], unlinked["name"]), "VENDOR_EXPENSE_BILLS_DB")
    (out / f"{name}.db.json").write_text(json.dumps(got, indent=2))
    return got


def search(page, text: str) -> None:
    box = page.get_by_placeholder(re.compile(r"^Search by")).first
    box.fill("")
    box.fill(text)
    page.wait_for_timeout(2000)
    page.wait_for_load_state("networkidle")


def tab_labels(page) -> list[str]:
    page.get_by_role("button", name="Vendor Ledger").wait_for(timeout=60_000)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1500)
    return [t.strip() for t in page.locator("div.border-b > button").all_inner_texts()]


seeded = answer(script("cashbook_bills_seed.py", STAMP, a.accountant), "CASHBOOK_BILLS_SEED")
expenses = {key: seeded[key][1] for key in ("ONE", "LATE")}
found = answer(
    script("expense_bills_db.py", *[x for key in ("ONE", "LATE") for x in seeded[key][:2]]), "EXPENSE_BILLS_DB"
)
bills = [b["name"] for key in ("ONE", "LATE") for b in found[expenses[key]]["bills"] if b["is_latest"]]
vendors = answer(script("vendor_expense_bills_seed.py", STAMP, *bills), "VENDOR_EXPENSE_BILLS_SEED")
linked, unlinked = vendors["LINKED"], vendors["UNLINKED"]
print(f"seeded: bills {bills} on {expenses}; vendors {linked['name']} / {unlinked['name']}")

with session(a.task, a.accountant, a.password) as (page, out):
    # 1. The seeded state.
    before = vendors_db(out, "00-seeded")
    expect(sorted(b["name"] for b in before[linked["name"]]["bills"]) == sorted(bills)
           and not before[linked["name"]]["on_cleanup_list"],
           f"DB: {linked['name']} has the two bills and is not on the cleanup list")
    expect(before[unlinked["name"]]["bills"] == [] and before[unlinked["name"]]["porter_invoices"] == []
           and before[unlinked["name"]]["on_cleanup_list"],
           f"DB: {unlinked['name']} has no bill or Porter Invoice and is on the cleanup list")

    # 2. Vendors -> Expense Vendors to clean up.
    sidebar(page, "Vendors")
    cleanup = page.get_by_role("button", name="Expense Vendors to clean up")
    cleanup.wait_for(timeout=60_000)
    save(page, out, "01-vendors-list")
    cleanup.click()
    page.get_by_text("Expense Vendors that no Expense bill").wait_for(timeout=30_000)
    search(page, unlinked["vendor_name"])
    row = page.locator("tbody tr").filter(has_text=unlinked["vendor_name"])
    row.first.wait_for(timeout=30_000)
    expect(row.count() == 1 and unlinked["name"] in row.first.inner_text(),
           f"the cleanup list shows {unlinked['name']} {unlinked['vendor_name']}")
    save(page, out, "02-cleanup-list-unlinked")
    search(page, linked["vendor_name"])
    page.wait_for_timeout(1500)
    expect(page.locator("tbody tr").filter(has_text=linked["vendor_name"]).count() == 0,
           f"the cleanup list does not show {linked['vendor_name']}, which bills link")
    save(page, out, "03-cleanup-list-linked-absent")

    # 3. The unlinked Expense Vendor's page has no Expense Bills tab.
    search(page, unlinked["vendor_name"])
    page.locator("tbody tr").filter(has_text=unlinked["vendor_name"]).first.get_by_role("link").first.click()
    labels = tab_labels(page)
    expect("Expense Bills" not in labels, f"{unlinked['name']}'s page has no Expense Bills tab: {labels}")
    save(page, out, "04-unlinked-vendor-page")

    # 4. The linked Expense Vendor's page: the Expense Bills tab lists its bills.
    sidebar(page, "Vendors")
    # "Expense Vendors 14", not "Expense Vendors to clean up": the tab carries its count beside the label.
    expense_tab = page.get_by_role("button", name=re.compile(r"^Expense Vendors\s*(?:\d|$)"))
    expense_tab.wait_for(timeout=60_000)
    expense_tab.click()
    search(page, linked["vendor_name"])
    page.locator("tbody tr").filter(has_text=linked["vendor_name"]).first.get_by_role("link").first.click()
    labels = tab_labels(page)
    expect("Expense Bills" in labels, f"{linked['name']}'s page has an Expense Bills tab: {labels}")
    save(page, out, "05-linked-vendor-page")
    page.get_by_role("button", name="Expense Bills").click()
    rows = page.locator("tbody tr")
    rows.filter(has_text=expenses["ONE"]).first.wait_for(timeout=30_000)
    page.wait_for_load_state("networkidle")
    save(page, out, "06-expense-bills-tab")
    headers = [h.strip() for h in page.locator("thead th").all_inner_texts()]
    for want in ("Invoice no. / date", "Spend date", "Expense", "Total", "Base", "GST", "Status", "File"):
        expect(want in headers, f"the tab has a {want} column")
    db_bills = {b["expense"]: b for b in before[linked["name"]]["bills"]}
    expect(rows.count() == len(bills), f"the tab lists {len(bills)} bills: {rows.count()}")
    for key, expense in expenses.items():
        text = re.sub(r"\s+", " ", rows.filter(has_text=expense).first.inner_text())
        bill = db_bills[expense]
        figures = [f"{round(float(bill[f])):,}" for f in ("invoice_amount", "invoice_base_amount", "invoice_gst_amount")]
        expect(all(f in text.replace("₹", "") for f in figures) and "View" in text,
               f"{key} {expense}: total, base and GST {figures} and a View link, as in the DB: {text}")
        status = "Auto-approved" if bill["auto_approved"] else bill["status"]
        expect(status in text, f"{key} {expense}: status {status}")

    # 5. Nothing was deleted.
    after = vendors_db(out, "07-after")
    expect(after[linked["name"]]["exists"] and after[unlinked["name"]]["exists"], "DB: both Vendors still exist")
    print(f"evidence: {out}")
