#!/usr/bin/env python3
"""Walk an Expense Vendor (#1817) through the screens that read Vendors.

    devenv.sh script <task> .claude/skills/verify/bin/expense_vendor_db.py      # once: make the Expense Vendor
    python3 .claude/skills/verify/bin/walk_expense_vendor.py --task <task> \
        --procurement-user <email> --accountant-user <email> --password <pw>

Part 1, as a Procurement Executive: the Procurement Dashboard's Total Vendors card and its ordinary / Expense split;
sidebar "Vendors" -> search the shop: its Expense Vendor badge and E- id; the Type column's filter offers
"Expense Vendor" and narrows the list to Expense Vendors; sidebar "Procurement Requests" -> "In Progress" -> a PR ->
"Add Vendors": the PO vendor picker does not offer the shop. Part 2, as an Accountant: sidebar "Vendors" -> the
shop's page -> "Edit Vendor Details": no address fields; the name is changed (toggling a " (edited)" suffix) and
Update saves it.

Every expected figure (the split, the shop's id and name) is read from the env DB by `expense_vendor_db.py --show`.
Exits 1 when a claim fails; each claim prints PASS or FAIL.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

from drive import save, session, sidebar

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--procurement-user", required=True)
ap.add_argument("--accountant-user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--pr", default=None, help="PR number in the In Progress tab (default: the first row)")
a = ap.parse_args()

HERE = Path(__file__).resolve().parent
DEVENV = HERE.parents[3] / "scripts" / "devenv" / "devenv.sh"
failures = []


def check(claim: str, seen, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {claim}  (seen: {seen})")
    if not ok:
        failures.append(claim)


def db() -> dict:
    """The Expense Vendor and the Total Vendors split, from the env DB."""
    text = subprocess.run(
        [str(DEVENV), "script", a.task, str(HERE / "expense_vendor_db.py"), "--show"],
        capture_output=True, text=True, check=True,
    ).stdout
    vendor = re.search(r"expense vendor: \{'name': '([^']+)', 'vendor_name': '([^']+)'", text)
    split = re.search(r"Total Vendors card: (\d+), split (\d+) ordinary / (\d+) Expense", text)
    if not vendor or not split:
        sys.exit(f"no Expense Vendor on the env: run expense_vendor_db.py first\n{text}")
    return {"id": vendor.group(1), "name": vendor.group(2), "total": int(split.group(1)),
            "ordinary": int(split.group(2)), "expense": int(split.group(3))}


def open_vendors_list(page, name: str):
    sidebar(page, "Vendors")
    box = page.get_by_placeholder(re.compile(r"^Search by")).first
    box.fill(name)
    page.wait_for_timeout(2000)
    page.wait_for_load_state("networkidle")
    return box


want = db()
print(f"env DB: {want}")
indian = lambda n: f"{n:,}" if n < 1000 else re.sub(r"(\d)(?=(\d\d)+\d$)", r"\1,", str(n))

with session(a.task, a.procurement_user, a.password) as (page, out):
    # 1. Total Vendors on the Procurement Dashboard.
    card = page.locator("a[href='/vendors']").filter(has_text="Total Vendors").first
    card.wait_for(timeout=60_000)
    page.wait_for_function(
        "el => /ordinary/.test(el.innerText)", arg=card.element_handle(), timeout=60_000)
    text = re.sub(r"\s+", " ", card.inner_text())
    save(page, out, "01-dashboard-total-vendors")
    check("Total Vendors counts every Vendor", text, f" {want['total']} " in f" {text} ".replace(",", ""))
    split = f"{indian(want['ordinary'])} ordinary · {indian(want['expense'])} Expense"
    check(f"the card shows the split '{split}'", text, split in text)

    # 2. The Vendors list: the shop's badge and id.
    box = open_vendors_list(page, want["name"])
    row = page.locator("tbody tr").filter(has_text=want["name"]).first
    row.wait_for(timeout=30_000)
    row_text = re.sub(r"\s+", " ", row.inner_text())
    save(page, out, "02-vendors-list-search")
    check("the shop is listed with the Expense Vendor type", row_text, "Expense Vendor" in row_text)
    check(f"its id reads E-{want['id'][-4:]}", row_text, f"E-{want['id'][-4:]}" in row_text)
    badge = row.get_by_text("Expense Vendor", exact=True).first
    check("its badge is the Expense Vendor badge (amber)", badge.get_attribute("class"),
          "amber" in (badge.get_attribute("class") or ""))

    # 3. The Type filter offers Expense Vendor and narrows the list to it.
    box.fill("")
    page.wait_for_timeout(1500)
    head = page.locator("thead th").filter(has_text=re.compile(r"^\s*Type")).first
    head.locator("svg").first.click()
    page.wait_for_timeout(1500)
    pop = page.locator("[data-radix-popper-content-wrapper]").first
    opts = re.sub(r"\s+", " ", pop.inner_text())
    save(page, out, "03-type-filter-open")
    check("the Type filter offers Expense Vendor", opts[:300], "Expense Vendor" in opts)
    pop.get_by_text("Expense Vendor", exact=False).first.click()
    page.keyboard.press("Escape")
    page.wait_for_timeout(2000)
    page.wait_for_load_state("networkidle")
    rows = page.locator("tbody tr").filter(has_text=re.compile(r"\w")).filter(has_not_text="No results")
    types = [re.sub(r"\s+", " ", rows.nth(i).inner_text()) for i in range(rows.count())]
    save(page, out, "04-type-filter-expense-vendor")
    check("filtered to Expense Vendor, every row is an Expense Vendor and the shop is one",
          f"{len(types)} rows", bool(types) and all("Expense Vendor" in t for t in types)
          and any(want["name"] in t for t in types))

    # 4. The PO vendor picker does not offer the shop.
    sidebar(page, "Procurement Requests")
    page.get_by_role("button", name=re.compile(r"^In Progress \d+$")).click()
    page.wait_for_load_state("networkidle")
    link = page.get_by_role("link", name=a.pr).first if a.pr else page.locator("table tbody tr a").first
    pr = link.inner_text()
    link.click()
    add = page.get_by_role("button", name=re.compile(r"^Add (More )?Vendors$"))
    add.wait_for(timeout=60_000)
    page.wait_for_load_state("networkidle")
    add.click()
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    picker = dialog.locator("input").first
    picker.click()
    page.locator("div[class*=-menu]").first.wait_for()
    picker.fill(want["name"])
    page.wait_for_timeout(1500)
    menu = re.sub(r"\s+", " ", page.locator("div[class*=-menu]").first.inner_text())
    save(page, out, "05-po-vendor-picker-search")
    check(f"PR {pr}: the PO vendor picker does not offer the shop", menu[:200], want["name"] not in menu)
    print(f"evidence: {out}")

with session(a.task, a.accountant_user, a.password) as (page, out):
    open_vendors_list(page, want["name"])
    page.locator("tbody tr").filter(has_text=want["name"]).first.get_by_role("link").first.click()
    edit = page.get_by_role("button", name=re.compile(r"Edit Vendor Details"))
    edit.wait_for(timeout=60_000)
    page.wait_for_load_state("networkidle")
    save(page, out, "06-expense-vendor-page")
    edit.click()
    name_box = page.locator("#vendorShopName")
    name_box.wait_for()
    page.wait_for_timeout(1000)
    form = page.locator("form").filter(has=name_box).first
    form_text = re.sub(r"\s+", " ", form.inner_text())
    save(page, out, "07-edit-vendor-form")
    check("Edit Vendor asks for no address", form_text[:400],
          not any(label in form_text for label in ("Address Line 1", "Pincode", "City", "State")))
    check("Edit Vendor offers no switch to Material & Service", "", page.locator("#vendorType").count() == 0)
    new_name = want["name"][: -len(" (edited)")] if want["name"].endswith(" (edited)") else want["name"] + " (edited)"
    name_box.fill(new_name)
    form.get_by_role("button", name=re.compile(r"^Update")).click()
    page.get_by_text(re.compile(r"updated successfully")).first.wait_for(timeout=30_000)
    save(page, out, "08-edit-vendor-saved")
    saved = db()
    check("Update saved the new name with no address", saved["name"], saved["name"] == new_name)
    print(f"evidence: {out}")

print("FAILED: " + "; ".join(failures) if failures else "ALL PASS")
sys.exit(1 if failures else 0)
