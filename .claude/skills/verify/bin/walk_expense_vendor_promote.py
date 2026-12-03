#!/usr/bin/env python3
"""Walk Add Vendor promoting an Expense Vendor (#1821, spec #1812) as a Procurement user, then pick it on a PO.

    devenv.sh script <task> .claude/skills/verify/bin/expense_vendor_promote_db.py   # done by the walk itself
    python3 .claude/skills/verify/bin/walk_expense_vendor_promote.py --task <task> --user <email> --password <pw>

Each run seeds a fresh Expense Vendor and a Payee named like it (`expense_vendor_promote_db.py`), then: sidebar
"Vendors" -> "New Vendor" -> type Material -> type the shop's GST: the form names the Expense Vendor, refuses the GST
until promotion is accepted, and offers "Promote this Expense Vendor"; accepting fills the shop name and PAN and the
GST passes. Contact, address, phone and "Use a payee already on record" (the seeded Payee, through "Use this
payee" and its confirmation) are filled, and "Promote" saves. The DB is read back: the same ID, type Material, an
Address, the Payee, one Vendor with the GST. Then sidebar "Procurement Requests" -> "In Progress" -> a PR -> "Add
Vendors": the PO vendor picker offers the shop, and it is picked.

Exits 1 when a claim fails; each claim prints PASS or FAIL.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from drive import save, session, sidebar

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--user", required=True, help="a Procurement user the app does not lock")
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


def db(*args) -> dict:
    text = subprocess.run(
        [str(DEVENV), "script", a.task, str(HERE / "expense_vendor_promote_db.py"), *args],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads([line for line in text.splitlines() if line.startswith("{")][-1])


seed = db()
print(f"seeded: {seed}")
SHOP, ID, GST = seed["vendor_name"], seed["vendor"], seed["gstin"]

with session(a.task, a.user, a.password) as (page, out):
    (out / "db-seed.json").write_text(json.dumps(seed, indent=1))
    # 1. Add Vendor, the way Procurement reaches it.
    sidebar(page, "Vendors")
    page.get_by_role("button", name=re.compile("New Vendor")).click()
    page.wait_for_url(re.compile(r"/vendors/new-vendor"), timeout=30_000)
    page.wait_for_load_state("networkidle")
    page.get_by_role("combobox").first.click()
    page.get_by_role("option", name="Material", exact=True).click()
    page.wait_for_timeout(800)
    gst = page.get_by_placeholder("enter gst...")
    gst.fill(GST)
    gst.blur()
    offer = page.get_by_test_id("promote-expense-vendor")
    offer.wait_for(timeout=30_000)
    form = page.locator("form")
    refusal = f"This GST belongs to the Expense Vendor {SHOP} ({ID}). Promote it below to add it as a Vendor."
    save(page, out, "01-gst-of-an-expense-vendor")
    offer_text = re.sub(r"\s+", " ", offer.inner_text())
    check("the form names the Expense Vendor holding the GST and offers to promote it", offer_text,
          SHOP in offer_text and ID in offer_text and "Promote this Expense Vendor" in offer_text)
    check("the GST is refused until the promotion is accepted", refusal, form.get_by_text(refusal).count() > 0)

    # 2. Accept: the shop's name and PAN start the form, the GST passes.
    offer.get_by_role("button", name="Promote this Expense Vendor").click()
    page.wait_for_timeout(800)
    save(page, out, "02-promotion-accepted")
    check("accepting fills the shop name", page.locator("#vendorShopName").input_value(),
          page.locator("#vendorShopName").input_value() == SHOP)
    check("accepting fills the PAN from the GST", page.get_by_placeholder("enter pan...").input_value(),
          page.get_by_placeholder("enter pan...").input_value() == seed["pan"])
    check("the GST is no longer refused", "", form.get_by_text(refusal).count() == 0)
    check("the offer says the ID is kept", re.sub(r"\s+", " ", offer.inner_text()), "keeps its ID" in offer.inner_text())

    # 3. The rest of Add Vendor, as for a new vendor.
    page.get_by_placeholder("enter person name...").fill("Walk Contact Person")
    page.get_by_placeholder("Building name, floor").fill("4 Walk Test Road")
    page.get_by_placeholder("6 digit PIN").fill(seed["pincode"])
    page.wait_for_timeout(2000)
    page.get_by_placeholder("Contact No", exact=True).fill("9876501234")
    page.get_by_text("Use a payee already on record").click()
    use = page.get_by_role("button", name="Use this payee").first
    use.wait_for(timeout=30_000)
    use.click()
    dialog = page.get_by_role("alertdialog")
    dialog.wait_for()
    dialog.get_by_role("checkbox").first.click()
    dialog.get_by_role("button", name=re.compile(r"^Yes, use")).click()
    page.wait_for_timeout(800)
    save(page, out, "03-form-filled")
    promote = form.get_by_role("button", name="Promote", exact=True)
    check("Submit reads Promote", promote.count(), promote.count() == 1)
    promote.click()
    page.get_by_text("Vendor promoted successfully.").first.wait_for(timeout=30_000)
    save(page, out, "04-promoted")

    after = db(ID)
    (out / "db-after-promote.json").write_text(json.dumps(after, indent=1))
    v = after["vendor"]
    check(f"the DB keeps the same ID {ID}, now type Material", (v["name"], v["vendor_type"]),
          v["name"] == ID and v["vendor_type"] == "Material")
    check("its address, contact and Payee were added",
          (after["address"], v["vendor_contact_person_name"], v["payee"]),
          bool(after["address"]) and after["address"]["address_line1"] == "4 Walk Test Road"
          and v["vendor_contact_person_name"] == "Walk Contact Person" and v["payee"] == seed["payee"])
    check("one Vendor holds the GST", after["vendors_with_gstin"], after["vendors_with_gstin"] == [ID])

    # 4. The promoted Vendor is offered on a new PO: the RFQ's Add Vendors picker.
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
    dlg = page.get_by_role("dialog")
    dlg.wait_for()
    picker = dlg.locator("input").first
    picker.click()
    page.locator("div[class*=-menu]").first.wait_for()
    picker.fill(SHOP)
    page.wait_for_timeout(1500)
    menu = re.sub(r"\s+", " ", page.locator("div[class*=-menu]").first.inner_text())
    save(page, out, "05-po-vendor-picker-offers-it")
    check(f"PR {pr}: the PO vendor picker offers the promoted Vendor", menu[:200], SHOP in menu)
    picker.press("Enter")  # the only option the search left
    page.wait_for_timeout(800)
    picked = dlg.locator("[class*=singleValue], [class*=multiValue]")
    chosen = re.sub(r"\s+", " ", " | ".join(picked.all_inner_texts()))
    save(page, out, "06-po-vendor-picked")
    check("it is picked in the dialog's select", chosen[:300], SHOP in chosen)
    print(f"evidence: {out}")

print("FAILED: " + "; ".join(failures) if failures else "ALL PASS")
sys.exit(1 if failures else 0)
