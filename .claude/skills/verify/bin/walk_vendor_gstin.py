"""Walk One GSTIN, one Vendor (#1815) as Procurement Lead: New Vendor and Edit Vendor refuse a GSTIN another Vendor
holds, with the message that names it, and nothing is saved.

    python3 .claude/skills/verify/bin/walk_vendor_gstin.py <env> <out dir> [function ...]

Writes nothing: both forms stop before the save. Two vendors with a GSTIN are picked from the env DB at the start
(db/); the DB is read again after each refused submit.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feature_walk import FeatureWalk, pin, settle, sidebar_ready  # noqa: E402

ROLE = "Procurement Lead"

FACTS_SQL = r'''
# Two ordinary vendors with a well-formed GSTIN, each the only vendor of its name (the vendor list is searched by
# name). An Expense Vendor's GSTIN is offered for promotion on New Vendor (#1821), not refused, so it is left out.
rows = frappe.db.sql("""
    SELECT v.name, v.vendor_name, v.vendor_gst FROM "tabVendors" v
    WHERE v.vendor_gst ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'
      AND v.vendor_type IS DISTINCT FROM 'Expense Vendor'
      AND (SELECT COUNT(*) FROM "tabVendors" o WHERE o.vendor_name = v.vendor_name) = 1
    ORDER BY v.creation DESC LIMIT 2""", as_dict=True)
emit({"holder": rows[0], "other": rows[1]})
'''

HOLDING_SQL = r'''
emit({"holding": frappe.get_all("Vendors", filters={"vendor_gst": sys.argv[1]}, pluck="name"),
      "other_gst": frappe.db.get_value("Vendors", sys.argv[2], "vendor_gst")})
'''

fw = FeatureWalk("Vendors › one GSTIN, one Vendor", "vendors.md")
w = fw.w
w.change("gstin_held", "Vendors › a GSTIN another Vendor holds is refused",
         "New Vendor and Edit Vendor refuse a GSTIN another Vendor holds and name that Vendor; the server and the "
         "database refuse it too, whatever its case or spacing (#1815).")
USER = fw.pick([ROLE])[ROLE]
facts = fw.db("facts", FACTS_SQL)
HOLDER, OTHER = facts["holder"], facts["other"]
HELD_GST = HOLDER["vendor_gst"]
MESSAGE = f"This GST is already registered to {HOLDER['vendor_name']}."


def held_message_check(page, form, label: str) -> None:
    shown = form.get_by_text(MESSAGE, exact=True)
    w.check("gstin_held", ROLE, f"{label}: \"{MESSAGE}\" under GST", "shown" if shown.count() else "not shown",
            shown.count() > 0)
    w.step(page, "gstin_held", "after", ROLE, USER, f"{label}: the form names the Vendor that holds {HELD_GST}.",
           pins=[pin(shown.first, "The Vendor holding this GSTIN.", "info")] if shown.count() else [])


def new_vendor() -> None:
    with fw.session(USER) as page:
        sidebar_ready(page)
        w.step(page, "gstin_held", "after", ROLE, USER, "Open Vendors from the sidebar.",
               click=page.locator('[data-sidebar="menu-button"]').get_by_text("Vendors", exact=True))
        settle(page)
        w.step(page, "gstin_held", "after", ROLE, USER, "Click New Vendor.",
               click=page.get_by_role("button", name=re.compile("New Vendor")))
        page.wait_for_url(re.compile(r"/vendors/new-vendor"), timeout=30_000)
        settle(page)
        page.get_by_role("combobox").first.click()
        page.get_by_role("option", name="Material", exact=True).click()
        settle(page, 800)
        gst = page.get_by_placeholder("enter gst...")
        gst.fill(HELD_GST)
        gst.blur()
        settle(page, 1000)
        held_message_check(page, page.locator("form"), "New Vendor")
        submit = page.locator("form").get_by_role("button", name=re.compile("Submit|Save|Create", re.I)).last
        w.step(page, "gstin_held", "after", ROLE, USER, "Submit anyway.", click=submit)
        settle(page, 2500)
        after = fw.db("new_vendor_after", HOLDING_SQL, HELD_GST, OTHER["name"])
        w.check("gstin_held", ROLE, f"New Vendor: DB still has one Vendor with {HELD_GST}",
                json.dumps(after["holding"]), after["holding"] == [HOLDER["name"]])
        still = bool(re.search(r"/vendors/new-vendor", page.url))
        w.check("gstin_held", ROLE, "New Vendor: the page stays on the form", page.url, still)


def edit_vendor() -> None:
    with fw.session(USER) as page:
        fw.open_vendor(page, "gstin_held", ROLE, OTHER["name"], OTHER["vendor_name"])
        w.step(page, "gstin_held", "after", ROLE, USER, f"{OTHER['vendor_name']}: open Edit.",
               click=page.get_by_role("button", name="Edit Vendor Details"))
        settle(page, 1500)
        sheet = page.get_by_role("dialog")
        gst = sheet.get_by_placeholder("enter gst...")
        gst.fill(HELD_GST)
        gst.blur()
        settle(page, 1000)
        held_message_check(page, sheet, "Edit Vendor")
        w.step(page, "gstin_held", "after", ROLE, USER, "Update anyway.",
               click=sheet.get_by_role("button", name="Update"))
        settle(page, 2500)
        after = fw.db("edit_vendor_after", HOLDING_SQL, HELD_GST, OTHER["name"])
        w.check("gstin_held", ROLE, f"Edit Vendor: {OTHER['name']} keeps its own GSTIN, {HELD_GST} stays on one Vendor",
                json.dumps(after), after["holding"] == [HOLDER["name"]] and after["other_gst"] == OTHER["vendor_gst"])
        open_ = page.get_by_role("dialog").count() > 0
        w.check("gstin_held", ROLE, "Edit Vendor: the form stays open", "open" if open_ else "closed", open_)


fw.run([("gstin_held", new_vendor), ("gstin_held", edit_vendor)])
fw.finish()
