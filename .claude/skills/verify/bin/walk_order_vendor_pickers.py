#!/usr/bin/env python3
"""Walk the order vendor pickers (#1813): the vendors a PO picker and the Delivery Challan picker offer.

    python3 .claude/skills/verify/bin/walk_order_vendor_pickers.py --task <task> \
        --procurement-user <email> --pm-user <email> --password <pw> [--pr <PR number>] [--project <name>] [--itm <ITM>]

Part 1, as a Procurement Executive: sidebar "Procurement Requests" -> the "In Progress" tab -> a PR's link -> its
RFQ page -> "Add Vendors": the PO vendor picker. Part 2, as a Project Manager: the dashboard card "Delivery Notes"
-> "View Existing Delivery Notes" for a project -> "Transfer Memos" -> an ITM -> a note's Vendor Delivery Challan
button: the Delivery Challan vendor picker.

Each picker's vendors are read from the `Vendors` list the page fetched (its filter and its row count) and printed
beside the DB's count of Vendors per type (`order_vendor_pickers_db.py`). Before #1813 the PO picker offered
Material and Material & Service vendors and the DC picker every Vendor; the counts show whether that still holds.
"""

import argparse
import json
import re
from urllib.parse import parse_qs, urlparse

from drive import save, session, sidebar

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--procurement-user", required=True)
ap.add_argument("--pm-user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--pr", default=None, help="PR number shown in the In Progress tab (default: the first row)")
ap.add_argument("--project", default=None, help="project label to pick on Delivery Notes (default: the first)")
ap.add_argument("--itm", default=None, help="ITM to open (default: the first under Transfer Memos)")
a = ap.parse_args()


def watch_vendor_lists(page):
    """Every `Vendors` list the page fetches: its filters and how many rows came back."""
    seen = []

    def on_response(resp):
        if "/api/resource/Vendors?" not in resp.url or resp.status != 200:
            return
        q = parse_qs(urlparse(resp.url).query)
        try:
            rows = len(resp.json().get("data", []))
        except Exception:
            return
        seen.append({"filters": q.get("filters", ["[]"])[0], "limit": q.get("limit", [""])[0], "rows": rows})

    page.on("response", on_response)
    return seen


report = {}

with session(a.task, a.procurement_user, a.password) as (page, out):
    lists = watch_vendor_lists(page)
    sidebar(page, "Procurement Requests")
    page.get_by_role("button", name=re.compile(r"^In Progress \d+$")).click()
    page.wait_for_load_state("networkidle")
    save(page, out, "01-pr-list")

    link = page.get_by_role("link", name=a.pr).first if a.pr else page.locator("table tbody tr a").first
    pr = link.inner_text()
    link.click()
    add = page.get_by_role("button", name=re.compile(r"^Add (More )?Vendors$"))
    add.wait_for(timeout=60_000)
    page.wait_for_load_state("networkidle")
    save(page, out, "02-rfq-page")

    add.click()
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    dialog.locator("input").first.click()
    options = page.locator("[class*=-menu] strong")
    options.first.wait_for()
    save(page, out, "03-po-vendor-picker-open")
    report["po_picker"] = {"pr": pr, "options_shown": options.count(), "vendor_lists_fetched": list(lists)}
    print(f"pr: {pr}")
    print(f"evidence: {out}")

with session(a.task, a.pm_user, a.password) as (page, out):
    lists = watch_vendor_lists(page)
    page.get_by_text("Delivery Notes", exact=True).first.click()
    page.get_by_role("button", name="View Existing DN").click()
    page.get_by_text("View Existing Delivery Notes").wait_for()
    page.wait_for_load_state("networkidle")
    save(page, out, "04-delivery-notes")

    page.get_by_role("main").get_by_role("combobox").first.click()
    (page.get_by_text(a.project, exact=False).last if a.project else page.locator("[class*=-option]").first).click()
    page.get_by_role("main").get_by_role("button", name="Transfer Memos", exact=True).click()
    page.wait_for_load_state("networkidle")
    itm_link = page.get_by_role("link", name=a.itm) if a.itm else page.get_by_role("link", name=re.compile(r"^ITM-")).first
    itm = itm_link.inner_text()
    save(page, out, "05-transfer-memos")
    itm_link.click()
    dc_button = page.locator('button[title^="Vendor Delivery Challan"]').first
    dc_button.wait_for(timeout=60_000)
    page.wait_for_load_state("networkidle")
    save(page, out, "06-itm-delivery-notes")

    dc_button.click()
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    dialog.locator("input[role=combobox]").first.click()
    page.locator("[class*=-option]").first.wait_for()
    page.wait_for_load_state("networkidle")
    save(page, out, "07-dc-vendor-picker-open")
    report["dc_picker"] = {"itm": itm, "vendor_lists_fetched": list(lists)}
    print(f"itm: {itm}")
    print(f"evidence: {out}")

print(json.dumps(report, indent=2))
