"""Walk branch fixes/02-12 (19 commits on develop 64e696ddb) on an env of the branch (after) and one of develop
(before). Every before part runs first, then every after part, then the DB-only compares, so one vite lane is
enough: the walk stops the other env and serves the side it needs (`devenv.sh serve --wait`).

  c1  PO page: one "Add Invoice/Credit" button (was Add Invoice + Add Credit); the form decides Invoice or Credit Note.
  c2  Expense Requests table no longer jumps while scrolling.
  c3  Project BoQ tab: a Committed By column on all three lists.
  c4  Asset category page: Assigned / Unassigned / Lost/Damaged tabs; Categories tab Lost/Damaged column.
  c5  Commission Report Tracker: "Download Approved Reports" (was "Bulk Approved Reports").
  c6  HOD Document print: the vendor row reads VENDOR (was CONSULTANT).
  c7  HOD Maintenance Checklist print: no seal & signature; other HOD documents keep it.
  c8  Expense invoices: pick up to 20 files; 2 or more are saved as one <expense>-invoice.pdf.
  c9  Credit note with no matched lines: "Goods returned? Yes" greyed out; saved as a Price credit.
  c10 Payment Done: the joined invoice is named after its expense.
  c11 Review fixes (no screen of their own: c9 and c10 show them).
  c12-c17 Company address from Project GST, one address format, SR Payment state, PO Invoice two lines, PO notes
      print, PO / WO preview address.
  c18 HOD: six documents filled zone by zone (Add Zone; one sheet per zone with a ZONE row).
  c19 Procurement sees "Payment Done / Reconciliation Pending" (view-only).
  c20 Payments: the Actions buttons no longer paint over the Type column.

    python3 .claude/skills/pr-walk/bin/walk_branch_fixes_02_12.py <out dir> [claim or fn ...] --after <env> \
        --before <env> --acc <email> --admin <email> --pmo <email> --nosee <email> --proc <email> \
        --head <commit> --data-note <text> [--password <pw>] [--seed-lost-damaged]

Name claims (c1 c3 ...) or functions (c1_after c15_show ...) right after <out dir> to walk only those.

Records are picked by query at the start of the run (FACTS, saved under db/), in the starting state each screen
needs. The after env is written to (a credit note, expense invoices, a PO note, HOD zones); on the before env the
walk adds an Add Credit credit note and a PO note. --seed-lost-damaged first marks one unassigned asset
Lost/Damaged on both envs with the app's own mark_lost_damaged (env data may have none; c4 needs one).

Needs poppler (pdftoppm, pdftotext, pdfinfo, pdfimages) on PATH. On a Mac without poppler, small wrappers that run
them in the frappe container work, with <out dir> under development/ so the container sees the same files.
Known data limits: the Commission "Filled Task" report's photos may 404 in a dev bucket (the PDF then refuses with
"broken image links"); no screen prints the "PO Invoice" format, so c15 is shown from a server print.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import struct
import subprocess
import sys
import time
import traceback
import zlib
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(HERE.parents[1] / "verify" / "bin"))
sys.path.insert(0, str(HERE))
from drive import session, sidebar  # noqa: E402
from playwright.sync_api import Locator  # noqa: E402

_pw_filter = Locator.filter


def _filter_visible(self, *args, visible=None, **kw):
    """Older Playwright (1.49) has no filter(visible=...); the 'visible=' selector engine does the same."""
    loc = _pw_filter(self, *args, **kw) if (args or kw) else self
    if visible is None:
        return loc
    return loc.locator("visible=true" if visible else "visible=false")


Locator.filter = _filter_visible
from record import Walk, pin  # noqa: E402

DEVENV = str(ROOT / "scripts/devenv/devenv.sh")

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("only", nargs="*")
ap.add_argument("--after", required=True)
ap.add_argument("--before", help="the before env; leave out for an after-side-only run (run only *_after functions)")
ap.add_argument("--acc", required=True, help="an Accountant")
ap.add_argument("--admin", required=True, help="an Admin")
ap.add_argument("--pmo", required=True, help="a PMO Executive (sees every project)")
ap.add_argument("--nosee", required=True, help="a role outside c5's list (Procurement Executive here): must not see c5's button")
ap.add_argument("--proc", required=True, help="a Procurement Executive with projects: PO / WO / vendor prints, PO notes")
ap.add_argument("--password", default="WalkPw-Fx0212")
ap.add_argument("--data-note", required=True)
ap.add_argument("--head", required=True, help="the commit the after env runs (shown on the page)")
ap.add_argument("--seed-lost-damaged", action="store_true",
                help="before the walk, mark one unassigned asset Lost/Damaged on both envs (c4 needs one)")
ap.add_argument("--title", default="fixes/02-12 vs develop: invoices, expense invoices, BoQ, assets, commission, HOD "
                "prints + zones, print addresses, PO notes, payments tabs")
a = ap.parse_args()
ENVS = {"after": a.after, "before": a.before or "(not walked)"}
out = Path(a.out)
VIEW = {"width": 1366, "height": 860}
PHONE = {"width": 390, "height": 844}
ACC, ADMIN, PMO, NOSEE, PROC = "Accountant", "Admin", "PMO Executive", "Procurement Executive", "Procurement Executive"
USER = {ACC: a.acc, ADMIN: a.admin, PMO: a.pmo, NOSEE: a.nosee, PROC: a.proc}

w = Walk(out, pr={"number": "fixes/02-12", "title": a.title,
                  "url": "", "author": "", "head": a.head, "base": "64e696ddb"},
         envs=ENVS, data_note=a.data_note)

w.change("c1", "1 · PO: one \"Add Invoice/Credit\" button; the form decides Invoice or Credit Note",
         "The PO page shows one \"Add Invoice/Credit\" button (header and Invoices card) and no \"Add Credit\" (before: \"Add Invoice\" and \"Add Credit\"); the new-entry form is titled \"Add Invoice/Credit\", \"Add Credit Note\" once Credit Note is picked. When the AI read fails, "
         "the form says the file could not be read and shows the Invoice / Credit Note choice; a Credit Note answers "
         "\"Goods returned?\". Yes (only offered when a line is matched to a PO item) -> is_credit_note 0, minus "
         "amounts and minus line qty (the PO's Invoice Qty goes down); with no matched lines Yes is greyed out with "
         "a line saying why, and the credit note is saved as No, only price / discount -> is_credit_note 1, minus "
         "amounts, Invoice Qty unchanged. Work Orders keep their one Add Invoice per card.")
w.change("c2", "2 · Expense Requests: the table no longer jumps while scrolling",
         "On the All tab, scrolling the list in small steps moves every row by exactly the scroll step: before, "
         "rows taller than the 45 px the table guessed made the list jump (+12 / +32 px); after, no jump.")
w.change("c3", "3 · Project BoQ tab: Committed By column",
         "A Committed By column beside BoQ Name on all three lists (all BoQs of a pre-Won project, Selected and Other "
         "BoQs of a Won one): the latest committer's full name (or user id when not in Nirmaan Users) and the time "
         "as \"19-Oct-2026, 04:12 PM\"; \"Not committed\" for a BoQ with no current sheet. Before: no such column.")
w.change("c4", "4 · Assets: Lost/Damaged tab on a category page, Lost/Damaged column on Categories",
         "A category's page has three tabs, Assigned / Unassigned / Lost/Damaged, each with its count; the search "
         "filters all three; a Lost/Damaged card keeps its red badge and offers no Assign (before: two sections, "
         "Lost/Damaged listed under Unassigned). The Categories tab has a Lost/Damaged column (also in Export); "
         "Unassigned = Assets - Assigned - Lost/Damaged (before: Assets - Assigned).")
w.change("c5", "5 · Commission Report Tracker: \"Download Approved Reports\"",
         "The tracker details page's header button reads \"Download Approved Reports\" (before: \"Bulk Approved "
         "Reports\"); it opens the same Approved Reports dialog; the same roles see it (Administrator, Admin, PMO, "
         "Project Manager, Design Lead) and others do not.")
w.change("c6", "6 · HOD Document print: VENDOR, not CONSULTANT",
         "The header table's vendor row of a printed HOD document is labelled \"VENDOR\" (before: \"CONSULTANT\"), "
         "with the same vendor name.")
w.change("c7", "7 · HOD Maintenance Checklist print: no seal & signature",
         "The Maintenance Checklist sheets carry no seal-and-signature image (before: they do); the space above the "
         "names is kept, so the sheet fits the page as before; another HOD document still shows the seal.")
w.change("c8", "8 · Expense invoices: up to 20 files, 2 or more saved as one PDF",
         "Pending Invoices Upload › Credit Card and Cashbook (Attach invoice), Edit Non-Project Expense and "
         "Payments › Payment Done (Upload Inv / Edit Inv): an \"Upload Attachments\" button with a stacked-files icon "
         "and \"Pick one or more PDFs or photos. Two or more are saved as one PDF.\"; one file saved as it is; 2 or more "
         "numbered and saved as one <expense>-invoice.pdf in the order picked; Excel / CSV not added; a damaged PDF "
         "refused; a joined PDF over 25 MB refused with no loose upload left; at 20 files the button greys out; a "
         "blocked save names its reason; the dialog stays open until the list has refreshed; at 390 px Save Invoice "
         "is reachable. Before: one file only (\"Upload New Attachment\").")

w.change("c9", "9 · Credit note with no matched lines: no \"Goods returned? Yes\"",
         "PO page › Add Invoice › Credit Note after the AI read fails: \"Goods returned? Yes\" is greyed out with a line "
         "under the question saying the items couldn't be read; the form says the file could not be read (not that no "
         "credit note was found). Saved: is_credit_note 1, the PO's Invoice Qty unchanged. Before the fix (the branch's "
         "commit a0b73d1f6) Yes could be picked and saved is_credit_note 0 with no lines, and Invoice Qty jumped to the "
         "ordered qty; develop (this walk's before env) has no such question: Add Credit chose the kind.")
w.change("c10", "10 · Payment Done: the joined invoice is named after its expense",
         "Payments › Payment Done, Type filtered to expenses, Upload Inv (or Edit Inv) on a Paid expense with 2 files: "
         "the saved file is <expense>-invoice.pdf, filed under the expense. Before the fix (commit a0b73d1f6): "
         "invoice-<hash>.pdf; develop (this walk's before env) takes one file only.")
w.change("c11", "11 · Review fixes for the credit-note and joined-invoice changes",
         "No new screen: its effect is c9 and c10 behaving as claimed (one upload target per call; the answer that takes "
         "effect drives the PDF-pick note).")
w.change("c12", "12 · Company address from Project GST",
         "SR Payment, PO Invoice, Asset Master Form, HOD Document and both Commission \"Filled Task\" prints read the "
         "company address from the Project GST record (29ABFCS9095N1Z9, Bengaluru, for a document with no GSTIN). After: "
         "the old typed address (\"1st Floor, 234, 9th Main\" / \"No.234 … Bangalore\") is nowhere; the address or "
         "Corporate Address reads \"<address>, Bengaluru - <pincode>, <state>\". PO Invoice with no GSTIN: before "
         "\"Company address details missing or project GST not set.\", after the Bengaluru address and \"GSTIN: "
         "29ABFCS9095N1Z9\". The Registered Address (Mumbai) and CIN lines are the same on both sides.")
w.change("c13", "13 · One company-address format",
         "Every print format's company address ends \"<city> - <pincode>, <state>\" (before: \"Bengaluru-560102\", "
         "\"Bengaluru- 560102\" or \"Bengaluru, Karnataka, 560102\"). Only that join differs between before and after.")
w.change("c14", "14 · SR Payment: the state once",
         "On the payment voucher the address ends at the pincode and the state shows once, on the \"GSTN | State | Code\" "
         "line; for a Noida GSTIN the State is \"Uttar Pradesh\" (before: \"Noida\").")
w.change("c15", "15 · PO Invoice: the address on two lines",
         "The PO Invoice header shows the street on one line and \"<city> - <pincode>, <state>\" on the next.")
w.change("c16", "16 · PO notes print",
         "PO Orders and PO Orders Without Rate print the PO screen's notes (note_points) as a numbered \"NOTES & TERMS:\" "
         "list (before: not printed). Old text in notes prints on both sides. A PO with no notes prints no block.")
w.change("c17", "17 · PO / WO screen preview: Project GST address",
         "The PO page's print preview (POPdf) and the WO page's (SRPdf) show the Project GST address for the document's "
         "GSTIN; the fallback for a GSTIN with no record now finds the Bengaluru record (BENGALURU_GSTIN) instead of a "
         "typed-in address.")
w.change("c18", "18 · HOD: six documents filled zone by zone",
         "Inventory List, Attic Stock List, Key List, Maintenance Checklist, Equipment Warranty and Completion Certificate: "
         "the form has \"Add Zone\" and the line \"Fill this document once per zone (floor, block or area) when the site "
         "needs it.\"; Add Zone renames the current zone and adds new ones; with 2+ zones the form shows zone tabs and "
         "\"N zones. Each zone prints as its own sheet.\"; saved as {zoneWise: true, zones: [...]}, zone 1 keeping the "
         "document's entries; the print has one sheet per zone with a ZONE row. One zone saves in today's shape. "
         "Before: no Add Zone.")
w.change("c19", "19 · Procurement sees Payment Done / Reconciliation Pending",
         "Project Payment & Expense for a Procurement Executive: tabs \"Payment Done / Reconciliation Pending\", "
         "\"Payment Done / Reconciliation Done\" and \"Payment Raised By Me\" (before: no Reconciliation Pending); "
         "still lands on Reconciliation Done; the new tab is view-only (no Actions column, no Mark Reconciled / Revert / Edit).")
w.change("c20", "20 · Payments: Actions no longer paint over Type",
         "On \"Payment Done / Reconciliation Pending\" and \"Payment Done / Reconciliation Done\", opened after another "
         "tab, the Actions buttons stay inside their column (before: they drew into the Type column). Mark Reconciled is "
         "a compact button.")
w.change("nw", "Not walked: reference copies, unused code, docs",
         "The repo .html copies of the print formats (reference files, no screen) were synced with the fixture; "
         "COMPANY_ADDRESS_BY_GST (unused) was removed; cb6a09a27 adds glossary entries (Price credit, Returned-goods "
         "credit) only.")
w.status("c11", "not_walked", "no screen of its own: its effect is c9 (the credit-note form's greyed Yes, the "
         "could-not-be-read line, is_credit_note 1, Invoice Qty unchanged) and c10 (Payment Done's "
         "<expense>-invoice.pdf); see those checks")
w.status("nw", "not_walked", "no screen: the .html copies are reference files the app never reads, "
         "COMPANY_ADDRESS_BY_GST had no caller, and the glossary is docs")

# ---------------------------------------------------------------- facts from the env DB

FACTS = r'''
import json, sys
import frappe
a = json.loads(sys.argv[1])
S = lambda q, *p: frappe.db.sql(q, p, as_dict=1)
f = {}
# c1: the newest Delivered PO with no invoice yet (so Invoice Qty starts at 0), every line delivered.
f["po"] = S("""select po.name, po.status, po.project, po.vendor_name from "tabProcurement Orders" po
    where po.status='Delivered' and not exists(select 1 from "tabVendor Invoices" v where v.document_name=po.name)
    and exists(select 1 from "tabPurchase Order Item" i where i.parent=po.name and i.received_quantity>0)
    order by po.creation desc limit 1""")[0]
f["po_items"] = S("""select name, item_name, quantity, received_quantity, invoice_qty from "tabPurchase Order Item"
    where parent=%s order by idx""", f["po"]["name"])
f["wo"] = S("""select name, project, vendor from "tabService Requests" where status='Approved'
    order by creation desc limit 1""")[0]
frappe.set_user(a["acc"])
f["acc_sees_po"] = len(frappe.get_list("Procurement Orders", filters={"name": f["po"]["name"]}))
f["acc_sees_wo"] = len(frappe.get_list("Service Requests", filters={"name": f["wo"]["name"]}))
frappe.set_user("Administrator")
# c2
f["exr_all"] = frappe.db.count("Expense Request")
# c3: a Won project with Selected and Other BoQs, committed and not; a pre-Won one with both too.
def boqs(project):
    rows = S("""select b.name, b.boq_name, b.status from "tabBOQs" b where b.project=%s order by b.creation""", project)
    for r in rows:
        s = S("""select s.owner, coalesce(s.committed_at, s.creation) at from "tabBoQ Sheet" s where s.boq=%s and s.is_current=1
            order by coalesce(s.committed_at, s.creation) desc limit 1""", r.name)
        r["last"] = s[0] if s else None
        if s:
            r["last"]["full_name"] = frappe.db.get_value("Nirmaan Users", s[0].owner, "full_name") or ""
    return rows
CUR = """exists(select 1 from "tabBoQ Sheet" s where s.boq=b.name and s.is_current=1)"""
won = S(f"""select p.name, p.project_name from "tabProjects" p join "tabBOQs" b on b.project=p.name
    where p.tendering_status='Won' group by 1,2
    having sum(case when b.status='Selected' then 1 else 0 end)>0 and sum(case when b.status!='Selected' then 1 else 0 end)>0
    and sum(case when {CUR} then 1 else 0 end)>0 and sum(case when {CUR} then 0 else 1 end)>0
    order by count(*) limit 1""")
f["won"] = dict(won[0], boqs=boqs(won[0].name)) if won else None
pre = S(f"""select p.name, p.project_name from "tabProjects" p join "tabBOQs" b on b.project=p.name
    where p.tendering_status='Tendering' group by 1,2
    having sum(case when {CUR} then 1 else 0 end)>0 and sum(case when {CUR} then 0 else 1 end)>0 and count(*) between 3 and 8
    order by count(*) desc, p.name limit 1""")
f["pre"] = dict(pre[0], boqs=boqs(pre[0].name)) if pre else None
frappe.set_user(a["pmo"])
f["pmo_sees_boqs"] = {k: len(frappe.get_list("BOQs", filters={"project": f[k]["name"]})) for k in ("won", "pre") if f[k]}
f["pmo_sees_sheets"] = len(frappe.get_list("BoQ Sheet", filters={"is_current": 1}, limit=5))
frappe.set_user("Administrator")
# c4: per category: assets, holder set, Lost/Damaged; and the asset type of each category.
f["cats"] = S("""select m.asset_category cat, c.category_type ctype, count(*) n,
    sum(case when coalesce(m.current_assignee,'')!='' then 1 else 0 end) asg,
    sum(case when m.lost_damaged=1 then 1 else 0 end) ld,
    sum(case when m.lost_damaged=1 and coalesce(m.current_assignee,'')!='' then 1 else 0 end) ld_held
    from "tabAsset Master" m left join "tabAsset Category" c on c.name=m.asset_category group by 1,2 order by 5 desc, 3 desc""")
ld_cat = f["cats"][0]["cat"] if f["cats"] and f["cats"][0]["ld"] else None
f["ld_cat"] = ld_cat
f["ld_assets"] = S("""select name, asset_name, asset_serial_number, current_assignee from "tabAsset Master"
    where asset_category=%s and lost_damaged=1 order by name""", ld_cat) if ld_cat else []
f["cat_assets"] = S("""select name, asset_name, coalesce(asset_serial_number,'') serial, coalesce(current_assignee,'') holder, lost_damaged from "tabAsset Master"
    where asset_category=%s order by name""", ld_cat) if ld_cat else []
# c5: the tracker of the project with the most tasks; the roles of the users.
f["tracker"] = S("""select r.name, r.project, r.project_name from "tabProject Commission Report" r
    where coalesce(r.hide_commission_report,0)=0 and r.project in (select project from "tabProject HOD Document")
    order by r.creation limit 1""") or S("""select name, project, project_name from "tabProject Commission Report"
    where coalesce(hide_commission_report,0)=0 order by creation limit 1""")
f["tracker"] = f["tracker"][0]
f["roles"] = {k: frappe.db.get_value("User", a[k], "role_profile_name") for k in ("acc", "admin", "pmo", "nosee")}
# c6 / c7: a project with a Maintenance Checklist and an Inventory List, both enabled.
hod = S("""select d.project, p.project_name, d.hod_system from "tabProject HOD Document" d join "tabProjects" p on p.name=d.project
    where d.document='maintenance_checklist' and d.disabled=0 and exists(select 1 from "tabProject HOD Document" x
    where x.project=d.project and x.hod_system=d.hod_system and x.document='inventory_list' and x.disabled=0)
    order by d.creation limit 1""")
f["hod"] = hod[0] if hod else None
if f["hod"]:
    f["hod"]["docs"] = {r.document: r.name for r in S("""select name, document from "tabProject HOD Document"
        where project=%s and hod_system=%s and document in ('maintenance_checklist','inventory_list')""",
        f["hod"]["project"], f["hod"]["hod_system"])}
html = frappe.db.get_value("Print Format", "HOD Document", "html") or ""
f["hod_label"] = "VENDOR" if '<td class="hd-hl">VENDOR</td>' in html else "CONSULTANT" if '<td class="hd-hl">CONSULTANT</td>' in html else "?"
f["hod_seal_false"] = "signature_band(ctx, seal=false)" in html
from nirmaan_stack.api.hod.project_info import VENDOR
f["hod_vendor"] = VENDOR
frappe.set_user(a["pmo"])
f["pmo_sees_hod"] = len(frappe.get_list("Project HOD Document", filters={"project": f["hod"]["project"]})) if f["hod"] else 0
f["pmo_sees_tracker"] = len(frappe.get_list("Project Commission Report", filters={"name": f["tracker"]["name"]}))
frappe.set_user("Administrator")
# c8
from frappe.utils.file_manager import get_max_file_size
f["max_file_size"] = get_max_file_size()
f["gcs_skip_file"] = "File" in (frappe.conf.get("ignore_gcs_upload_for_doctype") or [])
frappe.set_user(a["acc"])
from nirmaan_stack.api.expenses import card_invoices, cashbook_invoices
f["card_queue"] = len(card_invoices.get_card_invoice_queue())
f["cash_queue"] = len(cashbook_invoices.get_cashbook_invoice_queue())
frappe.set_user("Administrator")
f["loose_acc"] = frappe.db.count("File", {"owner": a["acc"], "attached_to_doctype": ["is", "not set"]})
print("JSON " + json.dumps(f, default=str))
'''

READ_HOD = r'''
import json, re, sys, frappe
res = {}
for key, name in json.loads(sys.argv[1]).items():
    html = frappe.get_print("Project HOD Document", name, print_format="HOD Document")
    srcs = re.findall(r'<img src="([^"]*nirmaan-seal-sign[^"]*)"', html)
    res[key] = {"seals": len(srcs), "seal_blanks": html.count('<div class="hd-seal-blank">'), "src": sorted(set(srcs))}
print("JSON " + json.dumps(res, default=str))
'''

NPE_PICK = r'''
import json, frappe
r = frappe.get_all("Non Project Expenses", fields=["name", "modified"], order_by="modified desc", limit=1)
print("JSON " + json.dumps(r[0] if r else {}, default=str))
'''

READ_PO = r'''
import json, sys, frappe
po = sys.argv[1]
f = {"items": frappe.db.sql("""select name, item_name, quantity, invoice_qty from "tabPurchase Order Item" where parent=%s
    order by idx""", (po,), as_dict=1),
     "invoices": frappe.db.sql("""select name, invoice_no, invoice_amount, invoice_base_amount, invoice_gst_amount,
    is_credit_note, status, invoice_attachment, (select count(*) from "tabVendor Invoice Line" l where l.parent=v.name) lines
    from "tabVendor Invoices" v where document_name=%s order by creation""", (po,), as_dict=1)}
print("JSON " + json.dumps(f, default=str))
'''

# The invoice now on each expense, its file read back: name, size, pages and each page's text.
READ_EXPENSES = r'''
import io, json, sys, frappe
from pypdf import PdfReader
a = json.loads(sys.argv[1])
res = {}
for name in a["names"]:
    dt = "Non Project Expenses" if frappe.db.exists("Non Project Expenses", name) else "Project Expenses"
    url = frappe.db.get_value(dt, name, "invoice_attachment")
    r = {"doctype": dt, "url": url}
    if url:
        fl = frappe.db.get_value("File", {"file_url": url}, ["name", "file_name", "file_size", "attached_to_name"], as_dict=1)
        r["file"] = fl
        if fl and url.lower().endswith(".pdf"):
            try:
                pdf = PdfReader(open(frappe.get_doc("File", fl.name).get_full_path(), "rb"))
                r["pages"] = len(pdf.pages)
                r["texts"] = [(p.extract_text() or "").strip()[:80] for p in pdf.pages]
            except Exception as e:
                r["read_error"] = str(e)[:200]
    res[name] = r
res["loose_acc"] = frappe.db.count("File", {"owner": a["acc"], "attached_to_doctype": ["is", "not set"]})
res["loose_admin"] = frappe.db.count("File", {"owner": a["admin"], "attached_to_doctype": ["is", "not set"]})
print("JSON " + json.dumps(res, default=str))
'''


FACTS_PRINT = r'''
import json, sys
import frappe
a = json.loads(sys.argv[1])
S = lambda q, *p: frappe.db.sql(q, p, as_dict=1)
BGL = "29ABFCS9095N1Z9"
f = {}
f["pgst"] = {g.gstin: g for g in frappe.get_all("Project GST", fields=["gstin", "address", "city", "state", "pincode"])}
f["pf_html"] = {n: bool(frappe.db.exists("Print Format", n)) for n in ("SR Payment", "PO Invoice", "PO Orders")}
# SR Payment: per company GSTIN, the newest Paid payment on a PO whose project bills under it (the voucher reads the
# project's GSTIN), the PO in a state whose page the Accountant opens.
f["vouchers"] = {}
for gst in f["pgst"]:
    r = S("""select p.name pay, p.document_name po, po.status from "tabProject Payments" p
        join "tabProcurement Orders" po on po.name=p.document_name join "tabProjects" pr on pr.name=po.project
        where p.document_type='Procurement Orders' and p.status='Paid' and pr.project_gst=%s and po.status='Delivered'
        order by p.creation desc limit 1""", gst)
    f["vouchers"][gst] = r[0] if r else None
frappe.set_user(a["acc"])
f["acc_sees_voucher_pos"] = {g: len(frappe.get_list("Procurement Orders", filters={"name": v["po"]})) for g, v in f["vouchers"].items() if v}
frappe.set_user(a["proc"])
projects = tuple(frappe.get_list("Projects", pluck="name", limit=0)) or ("-",)
frappe.set_user("Administrator")
f["proc_projects"] = len(projects)
EMPTY_NOTES = """coalesce(po.notes,'')='' and (po.note_points is null or po.note_points::text not like '%%"note"%%')"""
def po(where, *p, offset=0):
    r = S(f"""select po.name, po.status, po.project, po.project_name, po.vendor, po.vendor_name, coalesce(po.project_gst,'') project_gst,
        po.notes, po.note_points::text note_points from "tabProcurement Orders" po where po.project in %s and {where}
        order by po.creation desc limit 1 offset {offset}""", projects, *p)
    return r[0] if r else None
# c13 / c16 "no notes": a Delivered Bengaluru PO with no notes of either kind and a delivery note.
f["po_plain"] = po(f"""po.status='Delivered' and po.project_gst=%s and {EMPTY_NOTES} and exists(select 1 from
    "tabDelivery Notes" d where d.procurement_order=po.name and coalesce(d.is_return,0)=0)""", BGL)
# c16: a fresh PO to add a note to (still no notes), not the one above.
f["po_fresh"] = po(f"""po.status='Delivered' and po.project_gst=%s and {EMPTY_NOTES} and po.name!=%s""", BGL,
                   (f["po_plain"] or {}).get("name") or "-")
f["po_np"] = po("""po.status not in ('Inactive','Merged','Cancelled') and po.note_points::text like '%%"note"%%'""")
f["po_txt"] = po("""po.status not in ('Inactive','Merged','Cancelled') and coalesce(po.notes,'')!=''""")
f["dn"] = S("""select name, note_no from "tabDelivery Notes" where procurement_order=%s and coalesce(is_return,0)=0
    order by note_no limit 1""", f["po_plain"]["name"])[0] if f["po_plain"] else None
wo = S("""select name, project, vendor, project_gst from "tabService Requests" where status='Approved' and project in %s
    and project_gst=%s order by creation desc limit 1""", projects, BGL)
f["wo"] = wo[0] if wo else None
f["vendor"] = {"name": f["po_plain"]["vendor"], "vendor_name": f["po_plain"]["vendor_name"]} if f["po_plain"] else None
# PO Invoice (no screen): a Bengaluru PO and a PO with no project_gst, any.
f["poi_bgl"] = (f["po_plain"] or {}).get("name")
r = S("""select name from "tabProcurement Orders" where coalesce(project_gst,'')='' order by creation desc limit 1""")
f["poi_none"] = r[0].name if r else None
# HOD: the projects with an Equipment Warranty / Completion Certificate (the documents with the letterhead footer).
f["hod_letter"] = S("""select d.name, d.document, d.project, p.project_name, d.hod_system from "tabProject HOD Document" d
    join "tabProjects" p on p.name=d.project where d.document in ('equipment_warranty','completion_certificate') and d.disabled=0
    order by d.document""")
# Commission Filled Task: a Submitted task with a template, portrait and landscape.
def task(ls):
    r = S(f"""select c.name row, c.parent, c.task_name, r.project, r.project_name from "tabCommission Report Task Child Table" c
        join "tabProject Commission Report" r on r.name=c.parent
        join "tabCommission Report Tasks" t on t.task_name=c.task_name and t.category_link=c.commission_category
        where c.task_status='Submitted' and coalesce(r.hide_commission_report,0)=0 and coalesce(t.source_format,'')!=''
        and ({'' if ls else 'not '}(t.source_format ~* '"printOrientation"\\s*:\\s*"landscape"'))
        order by c.modified desc limit 1""")
    return r[0] if r else None
f["task_portrait"], f["task_landscape"] = task(False), task(True)
# Asset Master Form (no read-only screen): an assigned asset.
r = S("""select name, asset_name from "tabAsset Master" where coalesce(current_assignee,'')!='' order by modified desc limit 1""")
f["asset"] = r[0] if r else None
frappe.set_user(a["proc"])
f["proc_sees"] = {k: len(frappe.get_list(dt, filters={"name": f[k]["name"]})) for k, dt in
                  (("po_plain", "Procurement Orders"), ("po_fresh", "Procurement Orders"), ("po_np", "Procurement Orders"),
                   ("po_txt", "Procurement Orders"), ("wo", "Service Requests")) if f[k]}
frappe.set_user(a["pmo"])
f["pmo_sees"] = {"hod": [len(frappe.get_list("Project HOD Document", filters={"name": h["name"]})) for h in f["hod_letter"]],
                 "tasks": [len(frappe.get_list("Project Commission Report", filters={"name": t["parent"]}))
                           for t in (f["task_portrait"], f["task_landscape"]) if t]}
frappe.set_user("Administrator")
print("JSON " + json.dumps(f, default=str))
'''

# A print the role cannot reach on any screen, rendered on the server: base64 of the PDF.
# A print the role cannot reach on any screen: its HTML from the server (wkhtmltopdf in the container cannot reach the
# env's host name, so the walk's own Chromium turns the HTML into a PDF).
SERVER_HTML = r'''
import json, sys, frappe
a = json.loads(sys.argv[1])
import werkzeug
from frappe.utils.print_format import download_pdf
frappe.local.request = werkzeug.wrappers.Request(werkzeug.test.EnvironBuilder(method="GET", base_url="http://localhost:8000").get_environ())
frappe.local.form_dict = frappe._dict(doctype=a["doctype"], name=a["name"], format=a["format"])
html = frappe.get_print(a["doctype"], a["name"], print_format=a["format"], no_letterhead=1)
download_pdf(a["doctype"], a["name"], a["format"])
open("/tmp/lhw_print.pdf", "wb").write(frappe.local.response.filecontent)
print("JSON " + json.dumps({"html": html}))
'''

READ_NOTES = r'''
import json, sys, frappe
print("JSON " + json.dumps(frappe.db.get_value("Procurement Orders", sys.argv[1], ["note_points", "notes", "project_gst"],
                                               as_dict=1), default=str))
'''


def db_json(task: str, name: str, code: str, *args: str):
    src = out / "db" / f"{name}.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(code)
    res = subprocess.run([DEVENV, "script", task, str(src), *args], capture_output=True, text=True, timeout=600)
    (out / "db" / f"{name}.txt").write_text(res.stdout + res.stderr)
    line = next((ln for ln in res.stdout.splitlines() if ln.startswith("JSON ")), None)
    if line is None:
        raise RuntimeError(f"{name} on {task} printed no JSON:\n{res.stdout[-800:]}\n{res.stderr[-800:]}")
    return json.loads(line[5:])


ARGS = json.dumps({"acc": a.acc, "admin": a.admin, "pmo": a.pmo, "nosee": a.nosee, "proc": a.proc})
# --seed-lost-damaged: one unassigned asset of a category with assigned and unassigned ones, marked Lost/Damaged by the
# app's own function as the Admin user (setup, not proof; the same asset on both envs when they share data).
SEED_LD = r"""
import json, sys, frappe
from nirmaan_stack.api.assets.lost_damaged import mark_lost_damaged
if frappe.db.count("Asset Master", {"lost_damaged": 1}):
    print("JSON " + json.dumps({"seeded": None, "why": "a Lost/Damaged asset already exists"}))
else:
    c = frappe.db.sql('''select asset_category cat from "tabAsset Master" where coalesce(lost_damaged,0)=0 group by 1
        having sum(case when coalesce(current_assignee,'')!='' then 1 else 0 end)>=1
           and sum(case when coalesce(current_assignee,'')='' then 1 else 0 end)>=2 order by count(*) desc limit 1''')[0][0]
    x = frappe.db.sql('''select name from "tabAsset Master" where asset_category=%s and coalesce(current_assignee,'')=''
        and coalesce(lost_damaged,0)=0 order by name limit 1''', (c,))[0][0]
    frappe.set_user(sys.argv[1])
    mark_lost_damaged(x, "Walk setup (test env only): marked Lost/Damaged so the category tab can be walked")
    print("JSON " + json.dumps({"seeded": x, "category": c}))
"""
if a.seed_lost_damaged:
    for side in ("before", "after"):
        if ENVS[side] != "(not walked)":
            print(f"seed {side}:", db_json(ENVS[side], f"seed_lost_damaged_{side}", SEED_LD, a.admin), flush=True)
F = {"after": db_json(a.after, "facts_after", FACTS, ARGS)}
F["after"].update(db_json(a.after, "facts_print_after", FACTS_PRINT, ARGS))
if a.before:
    F["before"] = db_json(a.before, "facts_before", FACTS, ARGS)
    F["before"].update(db_json(a.before, "facts_print_before", FACTS_PRINT, ARGS))
FA = F["after"]
RUN = time.strftime("%H%M%S")
NEXT = {"n": 0}
SEEN: dict = {}


def dbn(side: str, name: str, code: str, *args: str):
    NEXT["n"] += 1
    return db_json(ENVS[side], f"{NEXT['n']:02d}-{name}-{side}", code, *args)


# ---------------------------------------------------------------- helpers


def base_of(page) -> str:
    return re.match(r"(https?://[^/]+)", page.url).group(1)


def settle(page, ms: int = 1500) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def login(side: str, role: str, view: dict = VIEW):
    class Ctx:
        def __enter__(self):
            self.cm = session(ENVS[side], USER[role], a.password)
            page, o = self.cm.__enter__()
            page.set_viewport_size(view)
            return page

        def __exit__(self, *exc):
            return self.cm.__exit__(*exc)
    return Ctx()




def sub_item(page, parent: str, label: str) -> None:
    """A sidebar entry under a parent (Admin Options › Projects): open the parent, click the sub-button."""
    sub = page.locator('[data-sidebar="menu-sub-button"]').get_by_text(label, exact=True)
    if not sub.count() or not sub.first.is_visible():
        sidebar(page, parent)
        page.wait_for_timeout(600)
    sub.first.click()
    settle(page, 2500)


def toast_text(page, timeout: int = 30_000) -> str:
    t = page.locator("li[role=status], [data-sonner-toast], ol li").filter(has_text=re.compile(r"\S")).first
    try:
        t.wait_for(timeout=timeout)
        return " ".join(t.inner_text().split())
    except Exception:
        return ""


def toast_loc(page):
    return page.locator("li[role=status], [data-sonner-toast]").first


def pdf_bytes(texts: list[str]) -> bytes:
    """A PDF of one page per text, made at run time."""
    pages, objs = [], []
    for k, t in enumerate(texts):
        body = f"BT /F1 28 Tf 72 700 Td ({t}) Tj ET".encode()
        page_no, content_no = 4 + 2 * k, 5 + 2 * k
        pages.append(page_no)
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                    b"/Resources << /Font << /F1 3 0 R >> >> >>" % content_no)
        objs.append(b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream")
    head = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % n for n in pages), len(pages)),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    return assemble(head + objs)


def assemble(objs: list[bytes]) -> bytes:
    pdf, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(pdf))
        pdf += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return pdf + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)


def big_pdf(mb: float, seed: int) -> bytes:
    """A one-page PDF of about `mb` MB: an uncompressed image of random pixels, so no join can shrink it."""
    side = int((mb * 1024 * 1024 / 3) ** 0.5)
    rnd = random.Random(seed)
    pixels = rnd.randbytes(side * side * 3)
    body = b"q 500 0 0 500 50 150 cm /Im1 Do Q"
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /XObject << /Im1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream",
            b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8 "
            b"/Length %d >>\nstream\n" % (side, side, len(pixels)) + pixels + b"\nendstream"]
    return assemble(objs)


def png(w_: int = 40, h: int = 60, rgb: bytes = b"\x30\x90\xd0") -> bytes:
    raw = b"".join(b"\x00" + rgb * w_ for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w_, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def fpdf(name: str, texts: list[str]) -> dict:
    return {"name": name, "mimeType": "application/pdf", "buffer": pdf_bytes(texts)}


def fpng(name: str) -> dict:
    return {"name": name, "mimeType": "image/png", "buffer": png()}


def show_pdf(page, pdf: Path, find: str | None = None):
    """Open page 1 of a PDF as an image in a new tab; box the word `find` on it if found. Uses poppler
    (pdftoppm, pdftotext, pdfimages). Returns (tab, box, text, pages, images per page)."""
    import html as _html
    dpi = 108  # 1.5 px per PDF point
    scale = dpi / 72
    stem = pdf.with_suffix("")
    subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-r", str(dpi), "-jpeg", "-singlefile", str(pdf),
                    str(stem) + ".p1"], check=True)
    img = Path(str(stem) + ".p1.jpg")
    text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    pages = int(re.search(r"Pages:\s+(\d+)", info).group(1))
    lst = subprocess.run(["pdfimages", "-list", str(pdf)], capture_output=True, text=True).stdout.splitlines()[2:]
    images = [sum(1 for ln in lst if ln.split() and ln.split()[0] == str(k)) for k in range(1, pages + 1)]
    box = None
    if find:
        bb = subprocess.run(["pdftotext", "-bbox", "-f", "1", "-l", "1", str(pdf), "-"], capture_output=True,
                            text=True).stdout
        m = next((m for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>', bb)
                  if _html.unescape(m.group(5)) == find), None)
        if m:
            x0, y0, x1, y1 = (float(m.group(k)) for k in range(1, 5))
            box = {"x": round(x0 * scale) - 4, "y": round(y0 * scale) - 4,
                   "w": round((x1 - x0) * scale) + 8, "h": round((y1 - y0) * scale) + 8}
    width = float(re.search(r"Page size:\s+([\d.]+)", info).group(1))
    tab = page.context.new_page()
    tab.set_viewport_size({"width": min(1366, round(width * scale)), "height": 860})
    tab.goto(img.resolve().as_uri())
    tab.wait_for_timeout(500)
    return tab, box, text, pages, images


def word_box(pdf: Path, word: str, page_no: int = 1) -> dict | None:
    """Box (in the 108 dpi render's pixels) of the first word `word` on page `page_no`."""
    import html as _html
    bb = subprocess.run(["pdftotext", "-bbox", "-f", str(page_no), "-l", str(page_no), str(pdf), "-"],
                        capture_output=True, text=True).stdout
    m = next((m for m in re.finditer(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)</word>', bb)
              if _html.unescape(m.group(5)) == word), None)
    if not m:
        return None
    k = 1.5
    x0, y0, x1, y1 = (float(m.group(i)) for i in range(1, 5))
    return {"x": round(x0 * k), "y": round(y0 * k), "w": round((x1 - x0) * k), "h": round((y1 - y0) * k)}


def body_text(page) -> str:
    return page.locator("body").inner_text()


# ---------------------------------------------------------------- c5 commission button

def open_tracker(page, side: str, role: str) -> None:
    t = F[side]["tracker"]
    sidebar(page, "Commission Report Tracker")
    settle(page, 2500)
    card = page.get_by_role("heading", name=t["project_name"].strip(), exact=True)
    card.first.wait_for(timeout=60_000)
    w.step(page, "c5", side, role, USER[role], f"Commission Report Tracker: open {t['project_name'].strip()}'s tracker.",
           click=card)
    settle(page, 3000)


def c5_side(side: str) -> None:
    label, other = ("Download Approved Reports", "Bulk Approved Reports") if side == "after" else \
        ("Bulk Approved Reports", "Download Approved Reports")
    with login(side, PMO) as page:
        open_tracker(page, side, PMO)
        btn = page.get_by_role("button", name=re.compile(r"(Download|Bulk) Approved Reports"))
        btn.first.wait_for(timeout=60_000)
        shown = [t.strip() for t in btn.all_inner_texts() if t.strip()]
        w.check("c5", PMO, f"the header button reads \"{label}\"", ", ".join(shown) or "none",
                label in shown and other not in shown, kind="must")
        w.step(page, "c5", side, PMO, a.pmo, f"The tracker's header: \"{label}\". Open it.", click=btn.filter(visible=True),
               pins=[pin(btn.filter(visible=True), f"\"{shown[0] if shown else '?'}\"", "info")])
        dlg = page.get_by_role("dialog").or_(page.get_by_role("alertdialog"))
        dlg.first.wait_for(timeout=30_000)
        title = " ".join(dlg.first.inner_text().split())[:120]
        w.check("c5", PMO, "it opens the Approved Reports dialog", title, "Approved Reports" in title, kind="must")
        w.step(page, "c5", side, PMO, a.pmo, "The Approved Reports dialog it opens.",
               pins=[pin(dlg.first.get_by_text(re.compile("Approved Reports")).first, "Same dialog on both sides.",
                         "info")])
    if side == "before":
        return
    with login(side, ADMIN) as page:
        open_tracker(page, side, ADMIN)
        btn = page.get_by_role("button", name=label).filter(visible=True)
        n = btn.count()
        w.check("c5", ADMIN, f"Admin sees \"{label}\"", str(n), n == 1)
        w.step(page, "c5", side, ADMIN, a.admin, f"As Admin: \"{label}\" shows.",
               pins=[pin(btn, "Admin sees it.", "info")] if n else [])
    with login(side, NOSEE) as page:
        entry = page.locator('[data-sidebar="menu-button"]').get_by_text("Commission Report Tracker", exact=True)
        has_entry = entry.count()
        w.check("c5", NOSEE, "the Procurement Executive has no Commission Report Tracker in the sidebar", str(has_entry),
                has_entry == 0, kind="info")
        # Setup, not proof of a route: this role has no menu entry, so the page is typed.
        page.goto(f"{base_of(page)}/commission-tracker/{F[side]['tracker']['name']}")
        settle(page, 5000)
        btn = page.get_by_role("button", name=re.compile(r"(Download|Bulk) Approved Reports"))
        n = btn.count()
        w.check("c5", NOSEE, "the Procurement Executive does not see the button (page opened by its URL)", str(n), n == 0)
        heading = page.get_by_role("heading", name=F[side]["tracker"]["project_name"].strip())
        w.step(page, "c5", side, NOSEE, a.nosee, "As a Procurement Executive (no sidebar entry; the tracker's URL typed as "
               "setup): the header has no Download Approved Reports.",
               pins=[pin(heading.first, f"No export button for this role ({n} found).", "info")] if heading.count() else [])
    w.check("c5", "roles", "Project Manager and Design Lead are in the button's role list too",
            "not walked: the PM login on this env has one project, with no commission tracker; no Design Lead user "
            "was walked", True, kind="info")


def c5_after() -> None:
    c5_side("after")


def c5_before() -> None:
    c5_side("before")


# ---------------------------------------------------------------- c6 / c7 HOD prints


def hod_pdf(page, side: str, doc_title: str, cid: str, fname: str) -> Path:
    row = page.get_by_role("row").filter(has_text=re.compile(rf"^\s*\d+\s*{re.escape(doc_title)}"))
    row.first.wait_for(timeout=60_000)
    dl = row.first.get_by_role("button", name="Download")
    with page.expect_download(timeout=180_000) as d:
        w.step(page, cid, side, PMO, a.pmo, f"Handover Documents › {doc_title}: Download.", click=dl)
    pdf = out / "files" / f"{fname}-{side}.pdf"
    pdf.parent.mkdir(exist_ok=True)
    d.value.save_as(str(pdf))
    return pdf


def c67_side(side: str) -> None:
    hod = F[side]["hod"]
    if not hod:
        w.status("c6", "not_walked", "no project with HOD documents in this env's data")
        return
    label = F[side]["hod_label"]
    w.check("c6", "data", f"the {side} env's HOD Document print format labels the vendor row",
            label, label == ("VENDOR" if side == "after" else "CONSULTANT"), kind="must")
    with login(side, PMO) as page:
        sidebar(page, "HOD Tracker")
        settle(page, 2500)
        card = page.get_by_role("heading", name=hod["project_name"].strip(), exact=True)
        card.first.wait_for(timeout=60_000)
        w.step(page, "c6", side, PMO, a.pmo, f"HOD Tracker: open {hod['project_name'].strip()}.", click=card)
        settle(page, 3000)
        tab = page.get_by_role("tab", name=re.compile(rf"^{re.escape(hod['hod_system'])}\b"))
        if tab.count():
            tab.first.click()
            settle(page, 1500)
        inv = hod_pdf(page, side, "Inventory List / Asset List", "c6", "inventory-list")
        mnt = hod_pdf(page, side, "Maintenance Checklist", "c7", "maintenance-checklist")
        want, gone = ("VENDOR", "CONSULTANT") if side == "after" else ("CONSULTANT", "VENDOR")
        tab_, box, text, pages, imgs = show_pdf(page, inv, want)
        has = bool(re.search(rf"\b{want}\b", text))
        vendor_ok = F[side]["hod_vendor"] in text
        gone_found = re.search(rf"\b{gone}\b", text)  # (python 3.9: no backslash inside an f-string's braces)
        w.check("c6", PMO, f"the Inventory List's header reads {want}, with the vendor's name", 
                f"{want} {'found' if has else 'missing'}; {gone} {'found' if gone_found else 'absent'};"
                f" vendor name {'found' if vendor_ok else 'missing'}", has and vendor_ok and not re.search(rf"\b{gone}\b", text))
        SEEN[f"inv_imgs_{side}"] = imgs
        nb = word_box(inv, "NIRMAAN", pages)
        w.step(tab_, "c6", side, PMO, a.pmo, f"Page 1 of the downloaded Inventory List ({pages} pages), rendered as an "
               "image.", pins=[pin(box, f"\"{want}\" row, vendor name beside it.", "info")] if box else [])
        if pages > 1 or nb:
            subprocess.run(["pdftoppm", "-f", str(pages), "-l", str(pages), "-r", "108", "-jpeg", "-singlefile", str(inv),
                            str(inv.with_suffix("")) + ".plast"], check=True)
            tab_.goto(Path(str(inv.with_suffix("")) + ".plast.jpg").resolve().as_uri())
            tab_.wait_for_timeout(400)
            area = {"x": nb["x"] - 60, "y": nb["y"] - 135, "w": nb["w"] + 120, "h": 125} if nb else None
            w.step(tab_, "c7", side, PMO, a.pmo, f"Inventory List, page {pages} (its signature band): the seal stays on "
                   "every document but the Maintenance Checklist.",
                   pins=[pin(area, "The seal's place above NIRMAAN: an empty frame, the seal image is not served on "
                             "this env (no frontend build); the print HTML has it.", "info")] if area else [])
        tab_.close()
        tab_, box, text, pages, imgs = show_pdf(page, mnt, want)
        SEEN[f"mnt_imgs_{side}"] = imgs
        SEEN[f"mnt_pages_{side}"] = pages
        has = bool(re.search(rf"\b{want}\b", text))
        w.check("c6", PMO, f"the Maintenance Checklist's header reads {want} too", "found" if has else "missing", has,
                kind="should")
        nb = word_box(mnt, "NIRMAAN")
        seal_area = {"x": nb["x"] - 60, "y": nb["y"] - 135, "w": nb["w"] + 120, "h": 125} if nb else None
        pins = [pin(box, f"\"{want}\".", "info")] if box else []
        if seal_area:
            pins.append(pin(seal_area, "The seal's place above NIRMAAN: " + (
                "an empty frame: the seal image is not served on this env (no frontend build); the print HTML has it" if side == "before"
                else "blank, no seal") + ".", "info"))
        w.step(tab_, "c7", side, PMO, a.pmo, f"Page 1 of the downloaded Maintenance Checklist ({pages} pages), rendered "
               "as an image.", pins=pins)
        tab_.close()


def c67_after() -> None:
    c67_side("after")


def c67_before() -> None:
    c67_side("before")


def c7_compare() -> None:
    H = {}
    for side in ("before", "after"):
        if F[side]["hod"]:
            H[side] = dbn(side, "hod-seal", READ_HOD, json.dumps(F[side]["hod"]["docs"]))
    if len(H) < 2:
        return
    b, x = H["before"]["maintenance_checklist"], H["after"]["maintenance_checklist"]
    w.check("c7", PMO, "the Maintenance Checklist's print HTML: no seal image; each seal's place is the blank space instead",
            f"before: {b['seals']} seal image(s), {b['seal_blanks']} blank(s); after: {x['seals']} seal image(s), "
            f"{x['seal_blanks']} blank(s)", b["seals"] > 0 and x["seals"] == 0 and x["seal_blanks"] == b["seals"])
    bi, xi = H["before"]["inventory_list"], H["after"]["inventory_list"]
    w.check("c7", PMO, "the Inventory List's print HTML keeps its seal image", f"before {bi['seals']}, after {xi['seals']}",
            bi["seals"] == xi["seals"] > 0)
    mb, ma = SEEN.get("mnt_pages_before"), SEEN.get("mnt_pages_after")
    w.check("c7", PMO, "the sheet fits the page as before: same page count", f"before {mb}, after {ma}", mb == ma)
    w.check("c7", "data", "the seal image shows in the downloaded PDFs",
            f"no: the PDF draws an empty frame where the seal goes; {', '.join(xi['src'])} is served from the built "
            "frontend (nirmaan_stack/public/frontend), which this dev bench has not built", False, kind="info")


# ---------------------------------------------------------------- c3 BoQ Committed By


def click_label(page, label: str, roles=("tab", "button", "radio", "menuitem", "link")):
    for r in roles:
        loc = page.get_by_role(r, name=label, exact=True).filter(visible=True)
        if loc.count():
            return loc.first
    return page.get_by_text(label, exact=True).filter(visible=True).first


def norm(t: str) -> str:
    return " ".join(t.split())


def commit_time(at: str) -> str:
    d = time.strptime(at[:19], "%Y-%m-%d %H:%M:%S")
    return time.strftime("%d-%b-%Y, %I:%M %p", d)


def expected_commit(b: dict) -> str:
    if not b["last"]:
        return "Not committed"
    return f"{b['last']['full_name'] or b['last']['owner']} {commit_time(str(b['last']['at']))}"


def head(page, name: str):
    """A table heading by its text. This app's <th> cells read as role "cell", not "columnheader", so match by CSS."""
    return page.locator("thead th").filter(has_text=re.compile(rf"^\s*{re.escape(name)}\s*$"))


def tables_on(page) -> list[dict]:
    """Every table on the page: its headers and its rows' cell texts."""
    return page.evaluate("""() => [...document.querySelectorAll('table')].filter(t => t.offsetParent).map(t => ({
        heads: [...t.querySelectorAll('thead th')].map(h => h.innerText.trim()),
        rows: [...t.tBodies[0]?.rows || []].map(r => [...r.cells].map(c => c.innerText.replace(/\\s+/g, ' ').trim()))}))""")


def open_project(page, side: str, proj: dict, won: bool) -> None:
    sub_item(page, "Admin Options", "Projects")
    tab = page.get_by_role("tab", name=re.compile(r"^Won Projects" if won else r"^Tendering Projects"))
    tab.first.click()
    settle(page, 1500)
    page.get_by_placeholder(re.compile(r"Search by Project Name")).fill(proj["project_name"].strip())
    settle(page, 2500)
    link = page.get_by_role("link", name=proj["project_name"].strip(), exact=True)
    link.first.wait_for(timeout=60_000)
    w.step(page, "c3", side, PMO, a.pmo, f"Admin Options › Projects › {'Won' if won else 'Tendering'} Projects, searched: "
           f"open {proj['project_name'].strip()}.", click=link)
    settle(page, 4000)


def c3_one(page, side: str, proj: dict, won: bool) -> None:
    open_project(page, side, proj, won)
    boq_tab = click_label(page, "BoQ" if won else "BOQs")
    w.step(page, "c3", side, PMO, a.pmo, "Open the project's BoQ tab.", click=boq_tab)
    head(page, "BoQ Name").first.wait_for(timeout=60_000)
    settle(page, 3000)
    tabs = tables_on(page)
    names = {b["boq_name"]: b for b in proj["boqs"]}
    lists = []
    for t in tabs:
        if "BoQ Name" not in t["heads"]:
            continue
        lists.append(t)
    w.check("c3", PMO, f"{'Won' if won else 'pre-Won'} project: the number of BoQ lists",
            str(len(lists)), len(lists) == (2 if won else 1) or not won, kind="info")
    for k, t in enumerate(lists):
        heads = t["heads"]
        has = "Committed By" in heads
        if side == "before":
            w.check("c3", PMO, f"list {k + 1}: no Committed By column (before)", ", ".join(h for h in heads if h), not has)
            continue
        bi = heads.index("BoQ Name")
        w.check("c3", PMO, f"list {k + 1}: Committed By sits right after BoQ Name",
                ", ".join(h for h in heads if h), has and heads.index("Committed By") == bi + 1)
        if not has:
            continue
        ci = heads.index("Committed By")
        # Several BoQs can share a name: compare each name's shown values with its BoQs' expected ones, as sets.
        shown: dict = {}
        for r in t["rows"]:
            if len(r) > ci:
                n = next((n for n in sorted(names, key=len, reverse=True) if r[bi].startswith(n)), None)
                if n:
                    shown.setdefault(n, []).append(norm(r[ci]))
        for n, vals in shown.items():
            group = [b for b in proj["boqs"] if b["boq_name"] == n]
            exp = sorted(norm(expected_commit(b)) for b in group)
            got = sorted(vals)
            # A name split over both lists: the shown values must each be one of the expected ones.
            ok = got == exp if len(got) == len(exp) else all(v in exp for v in got)
            w.check("c3", PMO, f"list {k + 1}, {n} ({len(group)} BoQ{'s' if len(group) > 1 else ''} of that name, "
                    f"{', '.join(sorted(set(b['status'] for b in group)))}): {' / '.join(exp)}", " / ".join(got), ok)
    col = head(page, "Committed By")
    cell = page.get_by_text("Not committed", exact=True)
    pins = []
    if side == "after" and col.count():
        pins.append(pin(col.first, "Committed By: name, then the commit's time.", "info"))
        if cell.count():
            pins.append(pin(cell.first, "A BoQ with no current sheet.", "info"))
    w.step(page, "c3", side, PMO, a.pmo, f"{proj['project_name'].strip()}: the BoQ list"
           + (" (Selected BoQs, headed \"BoQs\")" if won else " (every BoQ: the pre-Won list)") + ".", pins=pins)
    if won:
        other = page.get_by_role("heading", name=re.compile(r"^Other BoQs"))
        if other.count():
            other.first.scroll_into_view_if_needed()
            more = [pin(other.first, "Other BoQs: the same column." if side == "after" else "Other BoQs.", "info")]
            w.step(page, "c3", side, PMO, a.pmo, "Further down: Other BoQs.", pins=more)


def c3_side(side: str) -> None:
    f = F[side]
    for key in ("pre", "won"):
        if not f[key]:
            w.check("c3", "data", f"a {key} project with committed and uncommitted BoQs", "none in this data", False, kind="info")
    w.check("c3", PMO, "the PMO can see every BoQ of both projects", json.dumps(f["pmo_sees_boqs"]),
            all(f["pmo_sees_boqs"][k] == len(f[k]["boqs"]) for k in f["pmo_sees_boqs"]))
    with login(side, PMO) as page:
        if f["pre"]:
            c3_one(page, side, f["pre"], False)
        if f["won"]:
            c3_one(page, side, f["won"], True)


def c3_after() -> None:
    c3_side("after")


def c3_before() -> None:
    c3_side("before")


# ---------------------------------------------------------------- c4 assets Lost/Damaged


def num_of(t: str) -> int | None:
    m = re.search(r"-?\d+", t.replace(",", ""))
    return int(m.group()) if m else None


def open_assets(page, side: str) -> None:
    sub_item(page, "Admin Options", "Assets")
    cats = page.get_by_role("tab", name="Categories")
    cats.first.wait_for(timeout=60_000)
    w.step(page, "c4", side, ADMIN, a.admin, "Admin Options › Assets: open the Categories tab.", click=cats)
    settle(page, 3000)


def c4_side(side: str) -> None:
    f = F[side]
    cat = f["ld_cat"]
    if not cat:
        w.status("c4", "not_walked", "no category has a Lost/Damaged asset in this env's data")
        return
    row = next(c for c in f["cats"] if c["cat"] == cat)
    groups = {"assigned": [x for x in f["cat_assets"] if not x["lost_damaged"] and x["holder"]],
              "unassigned": [x for x in f["cat_assets"] if not x["lost_damaged"] and not x["holder"]],
              "lostDamaged": [x for x in f["cat_assets"] if x["lost_damaged"]]}
    w.check("c4", "data", f"{cat}: a Lost/Damaged asset never has a holder", f"{row['ld_held']} held of {row['ld']}",
            row["ld_held"] == 0, kind="info")
    with login(side, ADMIN) as page:
        open_assets(page, side)
        t = next((t for t in tables_on(page) if "Unassigned" in " ".join(t["heads"])), None)
        heads = t["heads"] if t else []
        w.check("c4", ADMIN, "Categories tab: a Lost/Damaged column" if side == "after" else "Categories tab: no "
                "Lost/Damaged column (before)", ", ".join(h for h in heads if h),
                ("Lost/Damaged" in heads) == (side == "after"))
        hi = {h: i for i, h in enumerate(heads)}
        bad = []
        for r in (t["rows"] if t else []):
            c = next((c for c in f["cats"] if r and r[hi.get("Category", 0)].startswith(c["cat"]) and len(r) > hi["Unassigned"]), None)
            if not c:
                continue
            exp_un = c["n"] - c["asg"] - (c["ld"] if side == "after" else 0)
            got = {k: num_of(r[hi[k]]) for k in ("Assets", "Assigned", "Unassigned", "Lost/Damaged") if k in hi}
            want = {"Assets": c["n"], "Assigned": c["asg"], "Unassigned": exp_un, "Lost/Damaged": c["ld"]}
            if any(got[k] != want[k] for k in got):
                bad.append(f"{c['cat']}: shown {got}, DB {dict((k, want[k]) for k in got)}")
            if c["cat"] == cat:
                SEEN[f"c4_row_{side}"] = got
        w.check("c4", ADMIN, "every category on the page: Assets, Assigned, " + (
            "Unassigned = Assets - Assigned - Lost/Damaged, Lost/Damaged" if side == "after"
            else "Unassigned = Assets - Assigned") + ", as in the DB", "; ".join(bad) or "all match",
                not bad)
        got = SEEN.get(f"c4_row_{side}", {})
        cell = page.get_by_role("row").filter(has=page.get_by_text(cat, exact=True)).first
        pins = [pin(cell, f"{cat}: " + ", ".join(f"{k} {v}" for k, v in got.items()), "info")]
        if side == "before" and got:
            pins.append(pin(cell.get_by_role("cell").nth(hi["Unassigned"]),
                            f"Unassigned {got.get('Unassigned')} counts the {row['ld']} Lost/Damaged asset(s).", "info"))
        cards = page.get_by_role("button", name=re.compile(r"^\d+ Unassigned$"))
        card_vals = [num_of(x) for x in cards.all_inner_texts()]
        col_sum = sum(num_of(r[hi["Unassigned"]]) or 0 for r in (t["rows"] if t else []) if len(r) > hi.get("Unassigned", 99))
        w.check("c4", ADMIN, "the Unassigned column adds up to the summary card's Unassigned"
                + (" (after: they agree)" if side == "after" else " (before: the column counted Lost/Damaged too)"),
                f"column sum {col_sum}, card {card_vals}", (card_vals == [col_sum]) if side == "after" else True,
                kind="must" if side == "after" else "info")
        if card_vals:
            w.step(page, "c4", side, ADMIN, a.admin, "The summary card above the Categories table.",
                   pins=[pin(cards.first, f"Card: {card_vals[0]} unassigned; the table's Unassigned column adds up to "
                             f"{col_sum}.", "info" if col_sum == card_vals[0] else "info")])
        exp = page.get_by_role("button", name="Export").filter(visible=True)
        if exp.count():
            with page.expect_download(timeout=60_000) as d:
                w.step(page, "c4", side, ADMIN, a.admin, f"Categories tab: the {cat} row. Export it.", click=exp, pins=pins)
            csvp = out / "files" / f"asset-categories-{side}.csv"
            csvp.parent.mkdir(exist_ok=True)
            d.value.save_as(str(csvp))
            import csv
            rows = list(csv.reader(csvp.read_text(encoding="utf-8-sig").splitlines()))
            head = rows[0] if rows else []
            line = next((r for r in rows[1:] if r and r[0].strip() == cat or cat in r[:2]), [])
            w.check("c4", ADMIN, "Export: a Lost/Damaged column" if side == "after" else "Export (before)",
                    f"header {head}; {cat}: {line}", ("Lost/Damaged" in head) == (side == "after"))
        else:
            w.step(page, "c4", side, ADMIN, a.admin, f"Categories tab: the {cat} row.", pins=pins)
        link = page.get_by_role("row").filter(has=page.get_by_text(cat, exact=True)).first.get_by_text(cat, exact=True)
        w.step(page, "c4", side, ADMIN, a.admin, f"Open the {cat} category.", click=link)
        settle(page, 3500)
        if side == "after":
            tabs = {k: page.get_by_role("tab", name=re.compile(rf"^{re.escape(k).replace('/', '.')}\s*\d+$")) for k in
                    ("Assigned", "Unassigned", "Lost/Damaged")}
            got = {k: num_of(v.first.inner_text()) if v.count() else None for k, v in tabs.items()}
            want = {"Assigned": len(groups["assigned"]), "Unassigned": len(groups["unassigned"]),
                    "Lost/Damaged": len(groups["lostDamaged"])}
            w.check("c4", ADMIN, f"three tabs with counts {want}", str(got), got == want)
            ld = tabs["Lost/Damaged"]
            w.step(page, "c4", side, ADMIN, a.admin, f"{cat}: three tabs, each with its count. Open Lost/Damaged.",
                   click=ld, pins=[pin(page.get_by_role("tablist").first, f"Shown {got}; DB {want}.", "info")])
            panel = page.get_by_role("tabpanel").first
            badge = panel.get_by_text("Lost/Damaged", exact=True)
            assign = panel.get_by_role("button", name=re.compile(r"^Assign$"))
            red = badge.first.evaluate("e => getComputedStyle(e).color") if badge.count() else ""
            w.check("c4", ADMIN, "every Lost/Damaged card keeps its red badge and offers no Assign",
                    f"{badge.count()} badges ({red}), {assign.count()} Assign buttons, "
                    f"{len(groups['lostDamaged'])} assets", badge.count() == len(groups["lostDamaged"]) and assign.count() == 0)
            w.step(page, "c4", side, ADMIN, a.admin, "The Lost/Damaged tab: the red badge, no Assign.",
                   pins=[pin(badge.first, f"Red badge ({red}); no Assign button on the tab.", "info")] if badge.count() else [])
            un = tabs["Unassigned"]
            un.first.click()
            settle(page, 1000)
            asg = page.get_by_role("tabpanel").first.get_by_role("button", name=re.compile(r"^Assign$"))
            w.check("c4", ADMIN, "the Unassigned tab still offers Assign", f"{asg.count()} Assign buttons",
                    asg.count() == len(groups["unassigned"]) or len(groups["unassigned"]) == 0, kind="should")
            term = groups["lostDamaged"][0]["serial"] or groups["lostDamaged"][0]["asset_name"]
            hit = lambda x: term.lower() in (x["asset_name"] + " " + x["serial"]).lower()
            want = {"Assigned": sum(map(hit, groups["assigned"])), "Unassigned": sum(map(hit, groups["unassigned"])),
                    "Lost/Damaged": sum(map(hit, groups["lostDamaged"]))}
            box = page.get_by_placeholder(re.compile(r"Search by asset name"))
            box.fill(term)
            settle(page, 1500)
            got = {k: num_of(v.first.inner_text()) if v.count() else None for k, v in tabs.items()}
            w.check("c4", ADMIN, f"search \"{term}\" filters all three tabs to {want} (name / serial matches)",
                    str(got), got == want)
            w.step(page, "c4", side, ADMIN, a.admin, f"Search \"{term}\": every tab's count follows it.",
                   pins=[pin(page.get_by_role("tablist").first, f"After the search: {got}.", "info")])
        else:
            text = body_text(page)
            names = [x["asset_name"] for x in groups["lostDamaged"]]
            has_tab = page.get_by_role("tab", name=re.compile(r"^Lost.Damaged")).count()
            w.check("c4", ADMIN, "before: no Lost/Damaged tab; the Lost/Damaged asset is listed on the page (under "
                    "Unassigned)", f"tab {has_tab}; {names[0]} {'listed' if names[0] in text else 'not listed'}",
                    has_tab == 0 and names[0] in text)
            un = page.get_by_text(re.compile(r"^Unassigned")).filter(visible=True)
            badge = page.get_by_text("Lost/Damaged", exact=True).filter(visible=True)
            w.step(page, "c4", side, ADMIN, a.admin, f"{cat}: two sections, Assigned and Unassigned.",
                   pins=[pin(un.first, "Unassigned section.", "info")] if un.count() else [])
            if badge.count():
                w.step(page, "c4", side, ADMIN, a.admin, "The Lost/Damaged asset sits in the Unassigned section.",
                       pins=[pin(badge.first, "Lost/Damaged, listed as Unassigned.", "info")])


def c4_after() -> None:
    c4_side("after")


def c4_before() -> None:
    c4_side("before")


# ---------------------------------------------------------------- c2 Expense Requests scroll

SCROLL_JS = """async (step) => {
  const table = document.querySelector('table');
  let sc = table;
  while (sc && !(sc.scrollHeight > sc.clientHeight + 5 && /(auto|scroll)/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
  const page = !sc;
  if (page) sc = document.scrollingElement;
  const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 30))));
  sc.scrollTop = 0; await frame(); await frame();
  const top = () => page ? 0 : sc.getBoundingClientRect().top;
  const rows = () => [...table.tBodies[0].rows].filter(r => r.innerText.trim());
  const key = r => (r.dataset.index || '') + '|' + r.innerText.replace(/\\s+/g, ' ').slice(0, 80);
  const firstVisible = () => rows().find(r => r.getBoundingClientRect().bottom > top() + 2);
  let anchor = firstVisible(), aKey = key(anchor), aY = anchor.getBoundingClientRect().top;
  const jumps = []; let steps = 0, last = sc.scrollTop, heights = new Set();
  for (let i = 0; i < 3000; i++) {
    sc.scrollTop = last + step; await frame();
    const now = sc.scrollTop, moved = now - last;
    if (moved <= 0) break;
    steps++;
    const same = rows().find(r => key(r) === aKey);
    if (same) {
      const y = same.getBoundingClientRect().top;
      const off = (y - aY) + moved;
      if (Math.abs(off) > 1) jumps.push({at: Math.round(now), px: Math.round(off), row: aKey.slice(0, 60)});
    }
    last = now;
    anchor = firstVisible(); aKey = key(anchor); aY = anchor.getBoundingClientRect().top;
    heights.add(Math.round(anchor.getBoundingClientRect().height));
  }
  return {container: page ? 'page' : (sc.className || sc.tagName).slice(0, 80), steps, end: Math.round(last),
          jumps, heights: [...heights].sort((x, y) => x - y), rows: rows().length};
}"""


def c2_side(side: str) -> None:
    with login(side, ADMIN) as page:
        sidebar(page, "Expenses")
        settle(page, 2500)
        all_tab = page.get_by_role("button", name=re.compile(r"^All \d+$"))
        all_tab.first.wait_for(timeout=60_000)
        n = num_of(all_tab.first.inner_text())
        w.check("c2", ADMIN, f"the All tab counts every Expense Request ({F[side]['exr_all']})", str(n),
                n == F[side]["exr_all"], kind="info")
        w.step(page, "c2", side, ADMIN, a.admin, "Expenses › Requests: open the All tab.", click=all_tab)
        settle(page, 3500)
        res = page.evaluate(SCROLL_JS, 20)
        (out / "db" / f"c2-scroll-{side}.json").write_text(json.dumps(res, indent=1))
        j = res["jumps"]
        sizes = sorted({x["px"] for x in j})
        w.check("c2", ADMIN, "scrolling the whole list in 20 px steps, the top row moves by exactly 20 px each step"
                + (" (after: no jump)" if side == "after" else " (before: the commit measured +12 / +32 px jumps)"),
                f"{len(j)} jumps over {res['steps']} steps ({res['rows']} rows drawn, row heights {res['heights']}"
                + (f"; jump sizes {sizes} px" if j else "") + ")",
                (not j) if side == "after" else bool(j), kind="must" if side == "after" else "info")
        SEEN[f"c2_{side}"] = res
        if j:
            page.evaluate("""(at) => { const t = document.querySelector('table'); let sc = t;
                while (sc && !(sc.scrollHeight > sc.clientHeight + 5 && /(auto|scroll)/.test(getComputedStyle(sc).overflowY))) sc = sc.parentElement;
                (sc || document.scrollingElement).scrollTop = at; }""", j[0]["at"])
            page.wait_for_timeout(600)
        body = page.locator("table tbody tr").filter(visible=True).first
        w.step(page, "c2", side, ADMIN, a.admin, f"The All tab after a full scroll in 20 px steps: {len(j)} jumps"
               + (f", the first at {j[0]['at']} px ({j[0]['px']:+d} px)" if j else "") + ".",
               pins=[pin(body, f"{len(j)} jumps in {res['steps']} steps" + (f"; sizes {sizes} px" if j else "")
                         + f"; rows {res['heights']} px tall.", "info")])


def c2_after() -> None:
    c2_side("after")


def c2_before() -> None:
    c2_side("before")


# ---------------------------------------------------------------- c1 PO invoices / credit notes


def search_list(page, combo_text: str, option: str, placeholder: str, value: str) -> None:
    page.get_by_role("combobox").filter(has_text=combo_text).first.click()
    page.get_by_role("option", name=option, exact=True).click()
    page.get_by_role("textbox", name=re.compile(placeholder)).fill(value)
    settle(page, 2500)


def open_po(page, side: str) -> None:
    po = F[side]["po"]["name"]
    sidebar(page, "Purchase Orders")
    settle(page, 2000)
    page.get_by_role("button", name=re.compile(r"^Delivered PO\s*\d+$")).first.click()
    settle(page, 2500)
    search_list(page, "Item in PO", "PO ID", r"^Search by PO ID", po)
    link = page.get_by_role("link", name=po, exact=True).or_(page.locator(f"a[href*='{po.replace('/', '&=')}']"))
    wait_search_hit(page, link, po)
    w.step(page, "c1", side, ACC, a.acc, f"Purchase Orders › Delivered PO, searched by PO ID: open {po}.", click=link)
    page.get_by_role("button", name=re.compile(r"^PO Attachments")).first.wait_for(timeout=60_000)
    settle(page, 2500)


def open_attachments(page, side: str) -> None:
    trig = page.get_by_role("button", name=re.compile(r"^PO Attachments"))
    w.step(page, "c1", side, ACC, a.acc, "Open PO Attachments (invoices and DCs).", click=trig)
    page.get_by_role("button", name=ADD_RX).first.wait_for(timeout=30_000)
    settle(page, 800)


ADD_RX = re.compile(r"^Add Invoice(.Credit)?$")  # no bare "/" in a regex Playwright gets (InvalidSelectorError)


def credit_note(page, no: str) -> dict:
    """Add Invoice -> a PDF the AI cannot read -> Credit Note. The read gave no lines matched to PO items, so
    "Goods returned? Yes" is greyed out with a line saying why, and the answer is No, only price / discount -> save."""
    page.get_by_role("button", name="Add Invoice/Credit", exact=True).first.click()
    dlg = page.get_by_role("alertdialog")
    dlg.get_by_text("Upload your invoice").wait_for(timeout=30_000)
    t0 = dlg.get_by_role("heading").first.inner_text().strip()
    w.check("c1", ACC, "the new-entry form on a PO is titled \"Add Invoice/Credit\"", repr(t0), t0 == "Add Invoice/Credit")
    w.step(page, "c1", "after", ACC, a.acc, "Add Invoice/Credit opens the form titled \"Add Invoice/Credit\".",
           pins=[pin(dlg.get_by_role("heading").first, f"Title: {t0}", "info" if t0 == "Add Invoice/Credit" else "must")])
    dlg.locator("input[type=file]").set_input_files(fpdf(f"walk-credit-{no}.pdf", [f"CREDIT NOTE {no}"]))
    dlg.locator("#invoice_no").wait_for(timeout=120_000)
    settle(page, 1500)
    ai = toast_text(page, 5000)
    kind = dlg.get_by_role("radiogroup", name="Invoice or Credit Note")
    w.check("c1", ACC, "the AI read fails here (no Gemini key) and the form shows the Invoice / Credit Note choice",
            f"toast \"{ai[:120]}\"; choice {'shown' if kind.count() else 'missing'}", kind.count() == 1)
    unread = dlg.get_by_text(re.compile(r"^The file could not be read\. If this document is a credit note"))
    old = dlg.get_by_text(re.compile(r"^The AI did not find a credit note"))
    w.check("c9", ACC, "after Auto-fill Failed the line under the choice says the file could not be read (not that the AI "
            "found no credit note)", f"\"could not be read\" {unread.count()}, \"did not find a credit note\" {old.count()}",
            unread.count() == 1 and old.count() == 0, kind="must")
    note = unread.first if unread.count() else old.first
    w.step(page, "c1", "after", ACC, a.acc, "Add Invoice, a PDF picked: the AI read failed, so the form asks "
           "\"This document is\" Invoice / Credit Note. Pick Credit Note.", click=kind.get_by_role("radio", name="Credit Note"),
           pins=[pin(note, "The line now says the file could not be read.", "info" if unread.count() else "must", "seen")])
    page.wait_for_timeout(500)
    t1 = dlg.get_by_role("heading").first.inner_text().strip()
    w.check("c1", ACC, "once Credit Note is picked the title turns \"Add Credit Note\"", repr(t1), t1 == "Add Credit Note")
    dlg.locator("#invoice_no").fill(no)
    dlg.locator("#invoice_date").fill(date.today().isoformat())
    for field, value in (("#invoice_amount", "1180"), ("#invoice_base_amount", "1000"), ("#invoice_gst_amount", "180")):
        if dlg.locator(field).count():
            dlg.locator(field).fill(value)
    page.wait_for_timeout(1500)
    btn = dlg.get_by_role("button", name=re.compile(r"^(Add Credit Note|Continue to line items)"))
    yes_radio, no_radio = dlg.locator("#credit_reason_returned"), dlg.locator("#credit_reason_price")
    yes_label = dlg.locator("label").filter(has_text="Yes, goods returned").first
    why = dlg.get_by_text(re.compile(r"^The PDF's items couldn't be read, so returned quantities can't be recorded\. "
                                     r"It will be saved as a price credit \(Invoice Qty unchanged\)\.$"))
    yes_off = yes_radio.count() == 1 and yes_radio.is_disabled()
    no_on = no_radio.get_attribute("data-state") == "checked" if no_radio.count() else False
    w.check("c9", ACC, "no lines matched to PO items: \"Yes, goods returned\" is greyed out (disabled)",
            f"Yes radio {'disabled' if yes_off else 'enabled or missing'}", yes_off, kind="must")
    w.check("c9", ACC, "the line under the question says why, word for word", f"{why.count()} shown", why.count() == 1,
            kind="must")
    w.check("c9", ACC, "the answer is \"No, only price / discount\" and the save button is enabled",
            f"No {'checked' if no_on else 'not checked'}; {btn.first.inner_text().strip()!r} "
            f"{'enabled' if btn.first.is_enabled() else 'disabled'}", no_on and btn.first.is_enabled(), kind="must")
    w.step(page, "c9", "after", ACC, a.acc, f"Credit Note {no}: number, date and ₹1,180 typed. \"Goods returned?\": Yes "
           "is greyed out, No is picked.",
           pins=[pin(yes_label, "Yes, goods returned: greyed out.", "info" if yes_off else "must", "seen"),
                 pin(why.first if why.count() else yes_label, "Why Yes is not offered: no PO item lines were read.",
                     "info" if why.count() else "must", "seen")])
    # Playwright refuses to click the label of a disabled radio, so force the click a user's tap makes.
    yes_label.click(force=True)
    page.wait_for_timeout(600)
    still_no = no_radio.get_attribute("data-state") == "checked"
    w.check("c9", ACC, "clicking the greyed Yes changes nothing: No stays picked",
            "No still checked" if still_no else "the answer changed", still_no, kind="must")
    w.step(page, "c9", "after", ACC, a.acc, f"Credit Note {no}: still \"No, only price / discount\". Save it.", click=btn,
           pins=[pin(dlg.locator("label").filter(has_text="No, only price / discount").first,
                     "No, only price / discount (Invoice Qty does not change).", "info")])
    t = toast_text(page, 30_000)
    dlg.wait_for(state="hidden", timeout=60_000)
    settle(page, 1500)
    return {"toast": t}


def c1_after() -> None:
    po = F["after"]["po"]["name"]
    w.check("c1", ACC, f"the Accountant can see {po} and WO {F['after']['wo']['name']}",
            f"{FA['acc_sees_po']} / {FA['acc_sees_wo']}", FA["acc_sees_po"] == FA["acc_sees_wo"] == 1)
    start = dbn("after", "po-start", READ_PO, po)
    with login("after", ACC) as page:
        open_po(page, "after")
        open_attachments(page, "after")
        add = page.get_by_role("button", name="Add Invoice/Credit", exact=True).filter(visible=True)
        old = page.get_by_role("button", name="Add Invoice", exact=True).filter(visible=True)
        credit = page.get_by_role("button", name="Add Credit", exact=True)
        w.check("c1", ACC, "PO page: the invoice buttons read \"Add Invoice/Credit\" (header + Invoices card), none reads "
                "\"Add Invoice\", no Add Credit", f"Add Invoice/Credit {add.count()}, Add Invoice {old.count()}, Add Credit "
                f"{credit.count()}", add.count() >= 1 and old.count() == 0 and credit.count() == 0, kind="must")
        w.step(page, "c1", "after", ACC, a.acc, "PO Attachments › Invoices: one button, \"Add Invoice/Credit\".",
               pins=[pin(add.last, "Add Invoice/Credit; no Add Credit beside it.", "info")])
        no = f"WALK-CN-{RUN}"
        credit_note(page, no)
        end = dbn("after", "po-after-credit", READ_PO, po)
        n = {i["invoice_no"]: i for i in end["invoices"]}.get(no)
        q0 = [i["invoice_qty"] for i in start["items"]]
        q1 = [i["invoice_qty"] for i in end["items"]]
        w.check("c9", ACC, f"{no} is saved as a price credit: is_credit_note 1, minus amounts",
                f"is_credit_note {n and n['is_credit_note']}, amount {n and n['invoice_amount']}, {n and n['lines']} lines",
                bool(n) and n["is_credit_note"] == 1 and float(n["invoice_amount"]) < 0, kind="must")
        w.check("c9", ACC, "the PO's Invoice Qty is unchanged", f"{q0} -> {q1}", q0 == q1, kind="must")
        w.check("c9", ACC, "the credit note keeps the picked file", f"{n and n['invoice_attachment']}",
                bool(n and n["invoice_attachment"]), kind="should")
        page.reload()
        settle(page, 4000)
        col = head(page, "Invoice Qty")
        w.step(page, "c9", "after", ACC, a.acc, f"{po} after the credit note: the Invoice Qty column.",
               pins=[pin(col.first, f"Invoice Qty {q0} at the start; {q1} after the credit note.",
                         "info" if q0 == q1 else "must")] if col.count() else [])
        wo_side(page, "after")


# The Add Invoice buttons of a Work Order page, grouped by the card each sits in (the nearest shadcn Card, class
# bg-card): the WO Details card has one and the Invoices card has one (walk pin 2), so one per card is the claim.
ADD_PER_CARD = """els => {
  const cards = new Map();
  for (const e of els) {
    const c = e.closest(".bg-card");
    const h = c && c.querySelector("h1,h2,h3,h4");
    const title = h ? (h.firstChild?.textContent || h.textContent || "").trim().replace(/\\d+$/, "").slice(0, 40) : "no card";
    const key = c || document.body;
    const v = cards.get(key) || {title, n: 0};
    v.n += 1;
    cards.set(key, v);
  }
  return [...cards.values()];
}"""


def wo_side(page, side: str) -> None:
    wo = F[side]["wo"]["name"]
    sidebar(page, "Work Orders")
    settle(page, 2000)
    page.get_by_role("button", name=re.compile(r"^All WO\s*\d+$")).first.click()
    settle(page, 2500)
    search_list(page, "Item in WO", "WO ID", r"^Search by WO ID", wo)
    link = page.locator(f"a[href*='/service-requests/{wo}']").first
    link.wait_for(timeout=60_000)
    w.step(page, "c1", side, ACC, a.acc, f"Work Orders › All WO, searched by WO ID: open {wo}.", click=link)
    add = page.get_by_role("button", name="Add Invoice", exact=True).filter(visible=True)
    add.first.wait_for(timeout=60_000)
    settle(page, 1500)
    credit = page.get_by_role("button", name="Add Credit", exact=True).filter(visible=True)
    cards = add.evaluate_all(ADD_PER_CARD)
    shown = ", ".join(f"{c['title'] or 'a card'}: {c['n']}" for c in cards)
    w.check("c1", ACC, f"Work Order {wo}: one Add Invoice per card, and no Add Credit (unchanged)",
            f"Add Invoice per card [{shown}]; Add Credit {credit.count()}",
            bool(cards) and all(c["n"] == 1 for c in cards) and credit.count() == 0)
    w.step(page, "c1", side, ACC, a.acc, f"Work Order {wo}: one Add Invoice in each card that has one.",
           pins=[pin(add.first, "Add Invoice (Work Orders never had Add Credit).", "info")])


def c9_before_save(page, dlg) -> None:
    """Before (develop): Add Credit -> a PDF the AI cannot read -> number, date, amounts -> Add Credit Note. Develop has
    no "Goods returned?" question: the button chose the kind. Saved, then the PO's Invoice Qty read back."""
    po = F["before"]["po"]["name"]
    start = dbn("before", "po-start", READ_PO, po)
    no = f"WALK-CNB-{RUN}"
    dlg.locator("input[type=file]").set_input_files(fpdf(f"walk-credit-{no}.pdf", [f"CREDIT NOTE {no}"]))
    dlg.locator("#invoice_no").wait_for(timeout=120_000)
    settle(page, 1500)
    ai = toast_text(page, 5000)
    q = dlg.get_by_text(re.compile(r"Goods returned"))
    kind = dlg.get_by_role("radiogroup", name="Invoice or Credit Note")
    w.check("c9", ACC, "before: the credit-note form has no \"Goods returned?\" question and no Invoice / Credit Note "
            "choice (Add Credit chose the kind)", f"toast \"{ai[:100]}\"; Goods returned {q.count()}; choice {kind.count()}",
            q.count() == 0 and kind.count() == 0, kind="info")
    dlg.locator("#invoice_no").fill(no)
    dlg.locator("#invoice_date").fill(date.today().isoformat())
    for field, value in (("#invoice_amount", "1180"), ("#invoice_base_amount", "1000"), ("#invoice_gst_amount", "180")):
        if dlg.locator(field).count():
            dlg.locator(field).fill(value)
    page.wait_for_timeout(1500)
    btn = dlg.get_by_role("button", name=re.compile(r"^(Add Credit Note|Continue to line items)"))
    w.step(page, "c9", "before", ACC, a.acc, f"Before: Add Credit, a PDF picked (the AI read failed), Credit Note {no} "
           "with number, date and ₹1,180. No \"Goods returned?\" question. Save it.", click=btn,
           pins=[pin(dlg.locator("#invoice_no"), "No Yes / No question on this side: the kind came from Add Credit.",
                     "info")])
    t = toast_text(page, 30_000)
    dlg.wait_for(state="hidden", timeout=60_000)
    settle(page, 1500)
    end = dbn("before", "po-after-credit", READ_PO, po)
    n = {i["invoice_no"]: i for i in end["invoices"]}.get(no)
    q0 = [i["invoice_qty"] for i in start["items"]]
    q1 = [i["invoice_qty"] for i in end["items"]]
    SEEN["c9_before"] = {"q0": q0, "q1": q1, "n": n}
    w.check("c9", ACC, f"before: {no} saved; the brief's \"before\" (Yes pickable, is_credit_note 0 with no lines, Invoice "
            "Qty jumping to the ordered qty) is the branch's own commit a0b73d1f6, not develop",
            f"toast \"{t[:80]}\"; is_credit_note {n and n['is_credit_note']}, amount {n and n['invoice_amount']}, "
            f"{n and n['lines']} lines; Invoice Qty {q0} -> {q1}", bool(n), kind="info")
    w.check("c9", ACC, "before (develop): an Add Credit credit note leaves Invoice Qty unchanged", f"{q0} -> {q1}",
            q0 == q1, kind="info")
    page.reload()
    settle(page, 4000)
    col = head(page, "Invoice Qty")
    w.step(page, "c9", "before", ACC, a.acc, f"{po} after the credit note (before): the Invoice Qty column.",
           pins=[pin(col.first, f"Invoice Qty {q0} at the start; {q1} after the credit note.", "info")]
           if col.count() else [])


def c1_before() -> None:
    with login("before", ACC) as page:
        open_po(page, "before")
        open_attachments(page, "before")
        add = page.get_by_role("button", name="Add Invoice", exact=True)
        credit = page.get_by_role("button", name="Add Credit", exact=True)
        w.check("c1", ACC, "before: PO Attachments has Add Invoice and Add Credit", f"Add Invoice {add.count()}, "
                f"Add Credit {credit.count()}", add.count() == 1 and credit.count() == 1)
        w.step(page, "c1", "before", ACC, a.acc, "PO Attachments › Invoices: two buttons, Add Invoice and Add Credit. "
               "Open Add Credit.", click=credit, pins=[pin(add, "Add Invoice", "info")])
        dlg = page.get_by_role("alertdialog")
        dlg.first.wait_for(timeout=30_000)
        w.step(page, "c1", "before", ACC, a.acc, "Add Credit opens the same upload form; the button chose the credit "
               "note's kind.", pins=[pin(dlg.get_by_text("Upload your invoice").first,
                                                                  "Same form as Add Invoice.", "info")])
        def c9_before() -> None:
            c9_before_save(page, dlg)
        guarded("c9", c9_before)
        if dlg.first.is_visible():
            page.keyboard.press("Escape")
            settle(page, 800)
        wo_side(page, "before")


# ---------------------------------------------------------------- c8 expense invoices


def open_queue(page, side: str, sub: str, role: str = ACC) -> None:
    sidebar(page, "Vendor Invoice Recon")
    settle(page, 1500)
    page.get_by_role("button", name="Pending Invoices Upload", exact=True).click()
    settle(page, 1500)
    tab = page.get_by_role("button", name=sub, exact=True)
    w.step(page, "c8", side, role, USER[role], f"Vendor Invoice Recon › Pending Invoices Upload: open {sub}.", click=tab)
    page.get_by_role("button", name="Attach invoice").first.wait_for(timeout=60_000)
    settle(page, 1500)


def queue_row(page):
    """The first row of the queue that offers Attach invoice."""
    return page.get_by_role("row").filter(has=page.get_by_role("button", name="Attach invoice")).first


def row_by(page, cells: list[str]):
    """The row holding every one of these cell texts (a row's text content runs its cells together, so match each)."""
    loc = page.get_by_role("row")
    for c in cells:
        loc = loc.filter(has_text=c)
    return loc.first


def attach_dialog(page, cells: list[str] | None = None, step: tuple | None = None):
    """Open Attach invoice on the row holding these cells (else the first one). Returns (dialog, expense, cells)."""
    row = queue_row(page) if cells is None else row_by(page, cells)
    cells = [ln for ln in (c.strip().split("\n")[0].strip() for c in row.get_by_role("cell").all_inner_texts())
             if len(ln) > 3 and ln != "Attach invoice"][:4]
    btn = row.get_by_role("button", name="Attach invoice")
    if step:
        w.step(page, "c8", step[0], step[1], USER[step[1]], step[2], click=btn)
    else:
        btn.click()
    dlg = page.get_by_role("alertdialog")
    dlg.wait_for(timeout=30_000)
    exp = re.search(r"Expense ID:\s*(\S+)", dlg.inner_text())
    return dlg, exp.group(1) if exp else "", cells


def picker_button(dlg):
    return dlg.locator("button:has(svg.lucide-files)").first


def save_btn(dlg):
    return dlg.get_by_role("button", name="Save Invoice")


def set_files(dlg, files: list[dict]) -> None:
    dlg.locator("input[type=file]").set_input_files(files)
    dlg.page.wait_for_timeout(800)


def save_and_toast(page, dlg) -> str:
    save_btn(dlg).click()
    t = toast_text(page, 120_000)
    page.wait_for_timeout(1200)
    return t


def cancel(page, dlg) -> None:
    dlg.get_by_role("button", name="Cancel").click()
    dlg.wait_for(state="hidden", timeout=30_000)
    settle(page, 800)


def loose(side: str) -> int:
    r = dbn(side, "loose-files", READ_EXPENSES, json.dumps({"names": [], "acc": a.acc, "admin": a.admin}))
    return r["loose_acc"]


def read_exp(side: str, names: list[str]) -> dict:
    return dbn(side, "expense-invoices", READ_EXPENSES, json.dumps({"names": names, "acc": a.acc, "admin": a.admin}))


def wait_close_and_row(page, dlg, cells: list[str]) -> dict:
    """Click Save Invoice, then watch: did the dialog stay open with its spinner, and was the saved row already gone
    from the list when it closed?"""
    save_btn(dlg).click()
    spinner_seen, t0 = False, time.time()
    while time.time() - t0 < 180:
        if not dlg.is_visible():
            break
        if not save_btn(dlg).count():
            spinner_seen = True
        page.wait_for_timeout(100)
    closed_after = round(time.time() - t0, 1)
    loc = page.get_by_role("row")
    for c in cells:
        loc = loc.filter(has_text=c)
    still = loc.count()
    t = toast_text(page, 5000)
    return {"spinner": spinner_seen, "closed_after": closed_after, "row_still_listed": still, "toast": t}


def c8_card_after(page) -> None:
    side, role = "after", ACC
    l0 = loose(side)
    open_queue(page, side, "Credit Card")
    dlg, exp, row_text = attach_dialog(page, step=(side, role, "Credit Card: Attach invoice on the first spend."))
    pb = picker_button(dlg)
    hint = dlg.get_by_text("Pick one or more PDFs or photos. Two or more are saved as one PDF.", exact=True)
    inp = dlg.locator("input[type=file]")
    accept, multiple = inp.get_attribute("accept") or "", inp.get_attribute("multiple")
    w.check("c8", role, "the button reads \"Upload Attachments\" with a stacked-files icon; the line under it",
            f"button \"{pb.inner_text().strip() if pb.count() else 'none'}\"; hint {'shown' if hint.count() else 'missing'}",
            pb.count() == 1 and pb.inner_text().strip() == "Upload Attachments" and hint.count() == 1)
    w.check("c8", role, "the chooser offers PDFs and photos only, several at once",
            f"accept=\"{accept}\", multiple={multiple is not None}",
            multiple is not None and "xls" not in accept and "csv" not in accept and ".pdf" in accept)
    w.step(page, "c8", side, role, a.acc, f"Upload Invoice for {exp}: the picker.",
           pins=[pin(pb, "Upload Attachments, stacked-files icon.", "info"), pin(hint, "The line under it.", "info")])
    xl, csvf = f"walk-sheet-{RUN}.xlsx", f"walk-list-{RUN}.csv"
    set_files(dlg, [{"name": xl, "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     "buffer": b"PK\x03\x04not-a-real-sheet"},
                    {"name": csvf, "mimeType": "text/csv", "buffer": b"a,b\n1,2\n"}])
    msg = dlg.get_by_text(re.compile(r"^Only PDFs and photos can be added"))
    listed = dlg.get_by_role("list", name="Invoice files").count()
    w.check("c8", role, f"an Excel and a CSV are not added: \"Only PDFs and photos can be added. Not added: {xl}, {csvf}.\"",
            (msg.first.inner_text() if msg.count() else "no line") + f"; files listed: {listed}",
            msg.count() == 1 and msg.first.inner_text().strip() == f"Only PDFs and photos can be added. Not added: {xl}, {csvf}."
            and listed == 0)
    w.step(page, "c8", side, role, a.acc, "An .xlsx and a .csv dropped in: neither is added.",
           pins=[pin(msg.first, "Only PDFs and photos; names the two left out.", "info")] if msg.count() else [])
    bad = f"walk-damaged-{RUN}.pdf"
    set_files(dlg, [{"name": bad, "mimeType": "application/pdf", "buffer": b"%PDF-1.4\n1 0 obj\n<< /Type /Cat"}])
    t = save_and_toast(page, dlg)
    w.check("c8", role, "a damaged PDF is refused: \"This PDF can't be read…\"", t[:220], "This PDF can't be read" in t)
    w.check("c8", role, "the dialog stays open after the refusal", "open" if dlg.is_visible() else "closed", dlg.is_visible())
    w.step(page, "c8", side, role, a.acc, f"{bad} (a cut-off PDF) picked and Save Invoice pressed: refused.",
           pins=[pin(toast_loc(page), t[:150] or "no message", "info" if "This PDF can't be read" in t else "must")]
           if toast_loc(page).count() else [])
    cancel(page, dlg)
    # Two large scans (~13.8 MB each, as the brief says): their join would be over 25 MB.
    dlg, _, _ = attach_dialog(page, row_text)
    bigs = [{"name": f"walk-scan-{k}-{RUN}.pdf", "mimeType": "application/pdf", "buffer": big_pdf(13.8, k)} for k in (1, 2)]
    set_files(dlg, bigs)
    t = save_and_toast(page, dlg)
    l1 = loose(side)
    limit = F[side]["max_file_size"] / 1024 / 1024
    w.check("c8", role, "two ~13.8 MB scans: refused as \"The joined PDF is … MB. It must be 25 MB or less. Remove a few "
            "files and save again.\"", t[:220], "The joined PDF is" in t and "25 MB or less" in t)
    w.check("c8", role, "no loose upload left behind", f"Accountant's unattached files {l0} -> {l1}", l1 == l0)
    w.step(page, "c8", side, role, a.acc, "Two ~13.8 MB scans picked, numbered 1 and 2, and Save Invoice pressed.",
           pins=[pin(toast_loc(page), t[:160] + ("" if "joined PDF" in t else f" (this env allows {limit:.0f} MB per "
                     "upload, so a 13.8 MB file is refused before any join)"),
                     "info" if "joined PDF" in t else "should", "seen")] if toast_loc(page).count() else [])
    cancel(page, dlg)
    # Three 9.5 MB scans: each under the env's upload limit, joined over 25 MB.
    dlg, _, _ = attach_dialog(page, row_text)
    mids = [{"name": f"walk-scan9-{k}-{RUN}.pdf", "mimeType": "application/pdf", "buffer": big_pdf(9.5, 10 + k)}
            for k in (1, 2, 3)]
    set_files(dlg, mids)
    t = save_and_toast(page, dlg)
    l2 = loose(side)
    w.check("c8", role, "three 9.5 MB scans (each within this env's upload limit): the join is refused, over 25 MB",
            t[:220], bool(re.search(r"The joined PDF is [\d.]+ MB\. It must be 25 MB or less\. Remove a few files and save "
                                     r"again\.", t)))
    w.check("c8", role, "and no loose upload is left behind", f"Accountant's unattached files {l0} -> {l2}", l2 == l0)
    w.step(page, "c8", side, role, a.acc, "Three 9.5 MB scans (about 28.5 MB together), Save Invoice: refused.",
           pins=[pin(toast_loc(page), t[:160] or "no message", "info")] if toast_loc(page).count() else [])
    cancel(page, dlg)
    # 20 files: the button greys out; then at 390 px wide Save Invoice can still be reached.
    dlg, _, _ = attach_dialog(page, row_text)
    set_files(dlg, [fpdf(f"walk-page-{k:02d}-{RUN}.pdf", [f"PAGE {k}"]) for k in range(1, 21)])
    pb = picker_button(dlg)
    pb.scroll_into_view_if_needed()
    w.check("c8", role, "at 20 files the button stays, greyed out: \"20 files is the most for one invoice.\"",
            f"\"{pb.inner_text().strip()}\", {'disabled' if pb.is_disabled() else 'enabled'}",
            pb.is_disabled() and pb.inner_text().strip() == "20 files is the most for one invoice.")
    w.step(page, "c8", side, role, a.acc, "20 files picked.", pins=[pin(pb, pb.inner_text().strip(), "info")])
    page.set_viewport_size(PHONE)
    page.wait_for_timeout(1200)
    sv = save_btn(dlg)
    sv.scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    b = sv.bounding_box()
    scrolls = dlg.evaluate("e => [e, ...e.querySelectorAll('*')].some(x => x.scrollHeight > x.clientHeight + 2 && "
                           "['auto', 'scroll'].includes(getComputedStyle(x).overflowY))")
    inside = bool(b) and b["y"] >= 0 and b["y"] + b["height"] <= PHONE["height"] and b["x"] >= 0 and b["x"] + b["width"] <= PHONE["width"]
    w.check("c8", role, "at 390 px wide the dialog scrolls and Save Invoice is reachable",
            f"a scrolling part: {scrolls}; Save Invoice at {b and {k: round(v) for k, v in b.items()}}", inside)
    w.step(page, "c8", side, role, a.acc, "The same dialog at 390 px wide, scrolled to its foot.",
           pins=[pin(sv, "Save Invoice, reached by scrolling the dialog.", "info")])
    page.set_viewport_size(VIEW)
    page.wait_for_timeout(800)
    cancel(page, dlg)
    # Three files: numbered, joined into one PDF in that order.
    dlg, exp, row_text = attach_dialog(page, row_text)
    files = [fpdf(f"walk-bill-a-{RUN}.pdf", ["WALK A1", "WALK A2"]), fpng(f"walk-photo-b-{RUN}.png"),
             fpdf(f"walk-bill-c-{RUN}.pdf", ["WALK C1"])]
    set_files(dlg, files)
    lst = dlg.get_by_role("list", name="Invoice files")
    nums = lst.locator("li > span:first-child").all_inner_texts() if lst.count() else []
    plan = dlg.get_by_text("Saved as one PDF, in this order.", exact=True)
    w.check("c8", role, "3 files: numbered 1, 2, 3, with \"Saved as one PDF, in this order.\"",
            f"numbers {nums}; line {'shown' if plan.count() else 'missing'}", nums == ["1", "2", "3"] and plan.count() == 1)
    w.step(page, "c8", side, role, a.acc, f"Upload Invoice for {exp}: a 2-page PDF, a photo and a 1-page PDF, in that "
           "order. Save Invoice.", pins=[pin(lst, "Numbered: the joined PDF's page order.", "info"),
                                         pin(plan, "Saved as one PDF, in this order.", "info")])
    r = wait_close_and_row(page, dlg, row_text)
    w.check("c8", role, "the dialog stays open, spinner showing, until the list has refreshed: the saved spend is "
            "already gone when it closes", f"spinner seen {r['spinner']}; closed after {r['closed_after']} s; the spend "
            f"still listed at close: {r['row_still_listed']}; toast \"{r['toast'][:80]}\"",
            r["spinner"] and r["row_still_listed"] == 0)
    first = queue_row(page)
    w.step(page, "c8", side, role, a.acc, f"After Save Invoice: the dialog closed and {exp} is off the Credit Card list.",
           pins=[pin(first, "The list's first spend now (the saved one is gone).", "info")] if first.count() else [])
    d = read_exp(side, [exp])[exp]
    texts = d.get("texts") or []
    w.check("c8", role, f"{exp}: saved as one {exp}-invoice.pdf of 4 pages in the order picked (A1, A2, the photo, C1)",
            f"{d.get('url')}; {d.get('pages')} pages; page texts {texts}",
            (d.get("url") or "").endswith(f"{exp}-invoice.pdf") and d.get("pages") == 4
            and texts[:2] == ["WALK A1", "WALK A2"] and texts[2] == "" and texts[3] == "WALK C1")
    SEEN["c8_card"] = exp


def c8_cash_after(page) -> None:
    side, role = "after", ACC
    open_queue(page, side, "Cashbook")
    dlg, exp, row_text = attach_dialog(page, step=(side, role, "Cashbook: Attach invoice on the first line."))
    one = f"walk-cash-{RUN}.pdf"
    set_files(dlg, [fpdf(one, ["WALK CASH"])])
    lst = dlg.get_by_role("list", name="Invoice files")
    nums = lst.locator("li > span:first-child").all_inner_texts() if lst.count() else []
    w.step(page, "c8", side, role, a.acc, f"Upload Invoice for {exp}: one PDF picked (no number: it is saved as it is). "
           "Save Invoice.", pins=[pin(lst, f"One file; first cell \"{nums[0] if nums else ''}\".", "info")] if lst.count() else [])
    r = wait_close_and_row(page, dlg, row_text)
    d = read_exp(side, [exp])[exp]
    fname = (d.get("file") or {}).get("file_name")
    w.check("c8", role, f"one file is saved as it is, its name kept ({one})", f"{d.get('url')} (file name {fname}); "
            f"{d.get('pages')} page(s); still listed {r['row_still_listed']}", fname == one and d.get("pages") == 1)


def pay_done(page, side: str, role: str, cid: str = "c8") -> None:
    sidebar(page, "Project Payment & Expense")
    settle(page, 2000)
    tab = page.get_by_role("button", name=re.compile(r"^Payment Done . Reconciliation Done"))
    w.step(page, cid, side, role, USER[role], "Project Payment & Expense: open Payment Done / Reconciliation Done.",
           click=tab)
    settle(page, 4000)
    th = head(page, "Type").first
    funnel = th.locator("svg").first  # the funnel icon sits before the sort button (its class is lucide-funnel now)
    w.step(page, cid, side, role, USER[role], "Filter the Type column.", click=funnel)
    pop = page.locator("[data-radix-popper-content-wrapper]").last
    for label in ("Project Expense", "Non Project Expense"):
        pop.get_by_text(re.compile(rf"^{label} \(\d+\)$")).first.click()
        page.wait_for_timeout(400)
    w.step(page, cid, side, role, USER[role], "Type: Project Expense and Non Project Expense ticked.",
           pins=[pin(pop, "Expenses only.", "info")])
    page.keyboard.press("Escape")
    settle(page, 3000)


def inv_row(page, label: str):
    return page.get_by_role("row").filter(has=page.get_by_role("button", name=label, exact=True)).first


def c8_paydone_after(page, edit: bool = True) -> None:
    """Payment Done: Upload Inv with 2 files on a Paid expense with no invoice yet; then, with `edit`, Edit Inv."""
    side, role = "after", ACC
    pay_done(page, side, role, "c10")
    row = inv_row(page, "Upload Inv")
    w.step(page, "c10", side, role, a.acc, "A Paid expense with no invoice: Upload Inv.",
           click=row.get_by_role("button", name="Upload Inv"))
    dlg = page.get_by_role("alertdialog")
    dlg.wait_for(timeout=30_000)
    exp = re.search(r"Expense ID:\s*(\S+)", dlg.inner_text()).group(1)
    dlg.locator("#invoice_date_update_id").fill(date.today().isoformat())
    dlg.locator("#invoice_ref_update_id").fill(f"WALK-REF-{RUN}")
    set_files(dlg, [fpdf(f"walk-paid-a-{RUN}.pdf", ["WALK PAID A"]), fpng(f"walk-paid-b-{RUN}.png")])
    w.step(page, "c10", side, role, a.acc, f"Upload Invoice for {exp}: date, ref and 2 files. Save Invoice.",
           click=save_btn(dlg), pins=[pin(dlg.get_by_role("list", name="Invoice files"), "2 files, numbered.", "info")])
    t = toast_text(page, 120_000)
    dlg.wait_for(state="hidden", timeout=120_000)
    settle(page, 2000)
    d = read_exp(side, [exp])[exp]
    w.check("c8", role, f"Payment Done › Upload Inv: {exp} gets one joined PDF of 2 pages",
            f"toast \"{t[:80]}\"; {d.get('url')}; {d.get('pages')} pages; texts {d.get('texts')}",
            d.get("pages") == 2 and (d.get("texts") or [""])[0] == "WALK PAID A")
    # An earlier run's file of the same name still on disk makes Frappe add a 6-character hash (walk pin 3:
    # `devenv.sh reset` keeps private/files), so <expense>-invoice<hash>.pdf counts as named after the expense too.
    fname = (d.get("file") or {}).get("file_name") or ""
    named = re.fullmatch(rf"{re.escape(exp)}-invoice(\w{{6}})?\.pdf", fname)
    attached = (d.get("file") or {}).get("attached_to_name")
    w.check("c10", role, f"its name is {exp}-invoice.pdf (a hash suffix only where an earlier run left that name on disk), "
            "filed under the expense", f"file name {fname or 'none'}; url {d.get('url')}; attached to {attached}",
            bool(named) and attached == exp, kind="must")
    if named and named.group(1):
        w.check("c10", role, "no hash suffix on the name", fname, False, kind="info")
    if not edit:
        return
    row = inv_row(page, "Edit Inv")
    w.step(page, "c8", side, role, a.acc, "A Paid expense with an invoice: Edit Inv.",
           click=row.get_by_role("button", name="Edit Inv"))
    dlg = page.get_by_role("alertdialog")
    dlg.wait_for(timeout=30_000)
    exp2 = re.search(r"Expense ID:\s*(\S+)", dlg.inner_text()).group(1)
    before = read_exp(side, [exp2])[exp2]
    if not dlg.locator("#invoice_date_update_id").input_value():
        dlg.locator("#invoice_date_update_id").fill(date.today().isoformat())
    if not dlg.locator("#invoice_ref_update_id").input_value():
        dlg.locator("#invoice_ref_update_id").fill(f"WALK-REF2-{RUN}")
    one = f"walk-replace-{RUN}.pdf"
    set_files(dlg, [fpdf(one, ["WALK REPLACE"])])
    warn = dlg.get_by_text("The current file will be replaced.")
    w.step(page, "c8", side, role, a.acc, f"Edit Invoice for {exp2}: one new file. Save Invoice.", click=save_btn(dlg),
           pins=[pin(warn.first, "The current file will be replaced.", "info")] if warn.count() else [])
    t = toast_text(page, 120_000)
    dlg.wait_for(state="hidden", timeout=120_000)
    d = read_exp(side, [exp2])[exp2]
    w.check("c8", role, f"Edit Inv replaces {exp2}'s invoice", f"{before.get('url')} -> {d.get('url')}",
            d.get("url") != before.get("url") and (d.get("file") or {}).get("file_name") == one)


def c8_npe_after(page) -> None:
    side, role = "after", ADMIN
    pay_done(page, side, role)
    row = page.get_by_role("row").filter(has_text="Non Project Expense").filter(
        has=page.get_by_role("button", name="Edit", exact=True)).first
    w.step(page, "c8", side, role, a.admin, "A Paid Non Project Expense: its Edit pencil.",
           click=row.get_by_role("button", name="Edit", exact=True))
    dlg = page.get_by_role("alertdialog")
    dlg.get_by_text("Edit Non-Project Expense").wait_for(timeout=30_000)
    settle(page, 1500)
    name = re.search(r"(NPE[-\w/]+|[A-Z]+-\d+-\d+)", dlg.inner_text())
    if not dlg.locator("#invoice_date_edit_npe").input_value():
        dlg.locator("#invoice_date_edit_npe").fill(date.today().isoformat())
    if not dlg.locator("#invoice_ref_edit_npe").input_value():
        dlg.locator("#invoice_ref_edit_npe").fill(f"WALK-NPE-{RUN}")
    pb = picker_button(dlg)
    w.check("c8", role, "Edit Non-Project Expense: the invoice field is the multi-file picker",
            pb.inner_text().strip() if pb.count() else "none", pb.count() == 1)
    set_files(dlg, [fpdf(f"walk-npe-a-{RUN}.pdf", ["WALK NPE A"]), fpdf(f"walk-npe-b-{RUN}.pdf", ["WALK NPE B"])])
    lst = dlg.get_by_role("list", name="Invoice files")
    save = dlg.get_by_role("button", name="Save Changes")
    exp_id = SEEN.get("npe_id")
    w.step(page, "c8", side, role, a.admin, "Edit Non-Project Expense › Invoice Attachment: 2 files picked. Save Changes.",
           click=save, pins=[pin(lst, "2 files, numbered.", "info")])
    t = toast_text(page, 120_000)
    dlg.wait_for(state="hidden", timeout=120_000)
    SEEN["npe_toast"] = t


def c8_after() -> None:
    with login("after", ACC) as page:
        c8_card_after(page)
    with login("after", ACC) as page:
        c8_cash_after(page)
    with login("after", ACC) as page:
        c8_paydone_after(page)


def c8_paydone_only() -> None:
    """The re-walk of c8 after its fix: Payment Done Upload Inv with 2 files only."""
    with login("after", ACC) as page:
        c8_paydone_after(page, edit=False)


def c8_npe() -> None:
    with login("after", ADMIN) as page:
        c8_npe_after(page)
    nm = dbn("after", "npe-last-saved", NPE_PICK, "").get("name")
    d = read_exp("after", [nm])[nm] if nm else {}
    w.check("c8", ADMIN, f"Edit Non-Project Expense saved {nm}'s invoice as one {nm}-invoice.pdf of 2 pages",
            f"toast \"{SEEN.get('npe_toast', '')[:80]}\"; {d.get('url')}; {d.get('pages')} pages; texts {d.get('texts')}",
            (d.get("url") or "").endswith(f"{nm}-invoice.pdf") and d.get("pages") == 2)


def c10_before() -> None:
    """Before (develop): Payment Done › Upload Inv takes one file, saved under its own name; no join, so the
    invoice-<hash>.pdf name the brief recalls (from the branch's commit a0b73d1f6) cannot arise here."""
    side, role = "before", ACC
    with login(side, ACC) as page:
        pay_done(page, side, role, "c10")
        row = inv_row(page, "Upload Inv")
        w.step(page, "c10", side, role, a.acc, "A Paid expense with no invoice: Upload Inv.",
               click=row.get_by_role("button", name="Upload Inv"))
        dlg = page.get_by_role("alertdialog")
        dlg.wait_for(timeout=30_000)
        exp = re.search(r"Expense ID:\s*(\S+)", dlg.inner_text())
        inp = dlg.locator("input[type=file]")
        multiple = inp.first.get_attribute("multiple") if inp.count() else None
        btn = dlg.get_by_text("Upload New Attachment", exact=True)
        w.check("c10", role, "before: Upload Inv takes one file (no join, so no joined-file name)",
                f"file inputs {inp.count()}; multiple={multiple is not None}; \"Upload New Attachment\" {btn.count()}",
                inp.count() >= 1 and multiple is None, kind="info")
        w.step(page, "c10", side, role, a.acc, f"Upload Invoice for {exp.group(1) if exp else '?'} (before): one file only.",
               pins=[pin(btn.first if btn.count() else dlg.first, "One file; saved under its own name.", "info")])
        cancel(page, dlg)


def c8_before() -> None:
    side, role = "before", ACC
    with login(side, ACC) as page:
        open_queue(page, side, "Credit Card")
        dlg, exp, _ = attach_dialog(page, step=(side, role, "Credit Card: Attach invoice on the first spend."))
        btn = dlg.get_by_text("Upload New Attachment", exact=True)
        inp = dlg.locator("input[type=file]")
        accept, multiple = inp.first.get_attribute("accept") or "", inp.first.get_attribute("multiple")
        text = " ".join(dlg.inner_text().split())
        w.check("c8", role, "before: one file only, \"Upload New Attachment\" (Excel / CSV accepted)",
                f"button {'shown' if btn.count() else 'missing'}; multiple={multiple is not None}; accept=\"{accept[:120]}\"",
                btn.count() >= 1 and multiple is None, kind="info")
        w.step(page, "c8", side, role, a.acc, f"Upload Invoice for {exp} (before): one file, \"Upload New Attachment\".",
               pins=[pin(btn.first, "Upload New Attachment: one file.", "info")] if btn.count() else [])
        cancel(page, dlg)


# ---------------------------------------------------------------- c12-c17 print formats

BGL = "29ABFCS9095N1Z9"

def pdf_text(pdf: Path) -> str:
    """The PDF's words in reading order, whitespace runs made one space."""
    return " ".join(subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout.split())


def pdf_text_kept(pdf: Path) -> str:
    """Like pdf_text, from -layout mode: plain mode drops a "-" at a line end as hyphenation, which turns a wrapped
    "Bengaluru -" / "560102" into "Bengaluru 560102" (and develop's "Bengaluru-" / "560102" into "Bengaluru560102")."""
    return " ".join(subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, text=True).stdout.split())


def new_addr(g: dict) -> str:
    return f"{g['address']}, {g['city']} - {g['pincode']}, {g['state']}"


def has_new_addr(text: str, g: dict) -> bool:
    """The record's address in the new join; PO Invoice puts the street and the city line on two lines (no comma)."""
    return bool(re.search(re.escape(g["address"]) + r",?\s*" + re.escape(f"{g['city']} - {g['pincode']}, {g['state']}"), text))


def html_text(src: Path) -> str:
    """The words of a print's HTML (a server print's footer is not drawn by Chromium, so read it from the HTML)."""
    import html as _html
    t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", src.read_text())
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", t)).split())


OLD_ADDR = re.compile(r"1st Floor, 234, 9th Main|No\.\s?234|9th Main")


def join_seen(text: str, g: dict) -> str:
    """Which company city/pincode join a print uses, for GSTIN record g."""
    c, p, s = re.escape(g["city"]), re.escape(g["pincode"]), re.escape(g["state"])
    for label, rx in (("\"{c} - {p}, {s}\" (new)", rf"{c} - {p}, {s}"), ("\"{c}-{p}\"", rf"{c}-{p}"),
                      ("\"{c}- {p}\"", rf"{c}- {p}"), ("\"{c}, {s}, {p}\"", rf"{c}, {s}, {p}"),
                      ("\"{c} - {p}\"", rf"{c} - {p}")):
        if re.search(rx, text):
            return label.format(c=g["city"], p=g["pincode"], s=g["state"])
    return "none of the known joins"


def mask_joins(text: str, pgst: dict) -> str:
    """Every company city/pincode join, in any of its old or new forms, made one token; so a before/after word diff
    shows only what else differs."""
    for g in pgst.values():
        c, p, s = re.escape(g["city"]), re.escape(g["pincode"]), re.escape(g["state"])
        text = re.sub(rf"{c}\s*(?:-|,)\s*(?:{s},\s*)?{p}(?:,\s*{s})?", "<CITY-PIN>", text)
    return text


def word_diff(a_: str, b_: str) -> list[str]:
    import difflib
    x, y = a_.split(), b_.split()
    out_ = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
        if op != "equal":
            out_.append(f"{op}: \"{' '.join(x[i1:i2])[:80]}\" -> \"{' '.join(y[j1:j2])[:80]}\"")
    return out_


PDFS: dict = {}  # (key, side) -> Path


def catch_pdf(page, cid: str, side: str, role: str, caption: str, click, key: str, pins=None) -> Path:
    with page.expect_download(timeout=180_000) as d:
        w.step(page, cid, side, role, USER[role], caption, click=click, pins=pins or [])
    pdf = out / "files" / f"{key}-{side}.pdf"
    pdf.parent.mkdir(exist_ok=True)
    d.value.save_as(str(pdf))
    PDFS[(key, side)] = pdf
    return pdf


def show_page(page, cid: str, side: str, role: str, pdf: Path, caption: str, find: str | None = None,
              pin_text: str = "", kind: str = "info", page_no: int = 1) -> None:
    """Render one page of a PDF as an image in a new tab and record it as a step, boxing the word `find`."""
    stem = str(pdf.with_suffix("")) + f".p{page_no}"
    subprocess.run(["pdftoppm", "-f", str(page_no), "-l", str(page_no), "-r", "108", "-jpeg", "-singlefile", str(pdf), stem],
                   check=True)
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    width = float(re.search(r"Page size:\s+([\d.]+)", info).group(1))
    tab = page.context.new_page()
    tab.set_viewport_size({"width": min(1366, round(width * 1.5)), "height": 860})
    tab.goto(Path(stem + ".jpg").resolve().as_uri())
    tab.wait_for_timeout(400)
    box = word_box(pdf, find, page_no) if find else None
    if box:
        box = {"x": box["x"] - 6, "y": box["y"] - 6, "w": box["w"] + 12, "h": box["h"] + 12}
    w.step(tab, cid, side, role, USER[role], caption, pins=[pin(box, pin_text, kind)] if box and pin_text else [])
    tab.close()


def page_of(pdf: Path, word: str) -> int:
    info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    for k in range(1, int(re.search(r"Pages:\s+(\d+)", info).group(1)) + 1):
        if word_box(pdf, word, k):
            return k
    return 1


def addr_checks(cid: str, side: str, role: str, what: str, text: str, g: dict, corporate: bool = False) -> None:
    """c12: after, the record's address in the new join and no old typed address; before, the old typed address."""
    old = OLD_ADDR.search(text)
    if side == "after":
        want = new_addr(g)
        has = has_new_addr(text, g)
        w.check(cid, role, f"{what}: the {'Corporate Address' if corporate else 'company address'} is \"{want}\" (Project "
                f"GST {g['gstin']}); the old typed address is nowhere",
                f"\"{want}\" {'found' if has else 'missing'}; old address {'found: ' + repr(old.group()) if old else 'absent'}",
                has and not old, kind="must")
    else:
        w.check(cid, role, f"{what} (before): the old typed address", f"old address {'found: ' + repr(old.group()) if old else 'absent'}; "
                f"join {join_seen(text, g)}", bool(old), kind="info")


def reg_cin(key: str) -> None:
    """The Registered Address (Mumbai) and CIN lines are the same on both sides."""
    a_, b_ = PDFS.get((key, "after")), PDFS.get((key, "before"))
    if not (a_ and b_):
        return
    txt = lambda p_: html_text(p_.with_suffix(".html")) if p_.with_suffix(".html").exists() else pdf_text(p_)
    ta, tb = txt(a_), txt(b_)
    grab = lambda t, rx: (re.search(rx, t) or [None])[0]
    for label, rx in (("Registered Address", r"Registered Address:.{0,160}?\d{6}[^ ]*"), ("CIN", r"CIN:?\s*[A-Z0-9]{21}")):
        xa, xb = grab(ta, rx), grab(tb, rx)
        if xa or xb:
            w.check("c12", "print", f"{key}: the {label} line is the same on both sides", f"before {xb!r}; after {xa!r}",
                    xa == xb, kind="should")


def diff_check(cid: str, key: str, allow: str = "") -> None:
    """c13: before and after differ only in the company address join (and, where `allow` says, in other claimed text)."""
    a_, b_ = PDFS.get((key, "after")), PDFS.get((key, "before"))
    if not (a_ and b_):
        w.check(cid, "print", f"{key}: before/after word diff", "one side missing", False, kind="info")
        return
    pg = F["after"]["pgst"]
    d = word_diff(mask_joins(pdf_text_kept(b_), pg), mask_joins(pdf_text_kept(a_), pg))
    w.check(cid, "print", f"{key}: with the company city/pincode joins masked, the before and after PDFs have the same "
            "words" + (f" ({allow})" if allow else ""), "; ".join(d)[:700] or "same words", not d,
            kind="should" if not allow else "info")


CUR = {"cid": "c1"}  # the claim being walked (set by guarded)


def wait_search_hit(page, link, what: str) -> None:
    """The list sometimes keeps showing every row after the search text is typed (the URL already carries it): wait
    20 s, then reload the page with that URL and wait again. A reload is logged and recorded as an info check."""
    try:
        link.first.wait_for(timeout=20_000)
    except Exception:
        print(f"search for {what} did not filter the list in 20 s; reloading", flush=True)
        page.reload()
        settle(page, 3000)
        link.first.wait_for(timeout=60_000)
        w.check(CUR["cid"], "walk", f"the list filters to {what} after typing it", "only after a page reload (the search "
                "text was in the box and the URL, the list still showed every row)", True, kind="info")


def open_po_named(page, side: str, role: str, cid: str, po: str) -> None:
    sidebar(page, "Purchase Orders")
    settle(page, 2000)
    page.get_by_role("button", name=re.compile(r"^All POs\s*\d+$")).first.click()
    settle(page, 2500)
    search_list(page, "Item in PO", "PO ID", r"^Search by PO ID", po)
    link = page.get_by_role("link", name=po, exact=True).or_(page.locator(f"a[href*='{po.replace('/', '&=')}']"))
    wait_search_hit(page, link, po)
    w.step(page, cid, side, role, USER[role], f"Purchase Orders › All POs, searched by PO ID: open {po}.", click=link)
    settle(page, 4000)


def po_sheet_downloads(page, side: str, role: str, cid: str, po: str, key: str, preview_note: str = "") -> dict:
    """PO page › Preview (the POPdf sheet) › Download, then Download Without Rate. Returns {format: pdf}."""
    prev = page.get_by_role("button", name=re.compile(r"^\s*Preview\s*$")).filter(visible=True)
    prev.first.wait_for(timeout=60_000)
    w.step(page, cid, side, role, USER[role], f"{po}: Preview.", click=prev)
    sheet = page.get_by_role("dialog")
    sheet.first.wait_for(timeout=30_000)
    settle(page, 2500)
    res = {}
    dl = sheet.first.get_by_role("button", name="Download", exact=True)
    res["PO Orders"] = catch_pdf(page, cid, side, role, f"{po}: the PO preview sheet{preview_note}. Download (PO Orders).",
                                 dl, f"{key}-po-orders")
    settle(page, 1500)
    dl2 = sheet.first.get_by_role("button", name="Download Without Rate", exact=True)
    res["PO Orders Without Rate"] = catch_pdf(page, cid, side, role, f"{po}: Download Without Rate (PO Orders Without "
                                              "Rate).", dl2, f"{key}-po-norate")
    page.keyboard.press("Escape")
    settle(page, 800)
    return res


def c12_voucher(side: str) -> None:
    """SR Payment: PO page › Payment Details / Refunds › Download Voucher, one per company GSTIN with a Paid payment."""
    f = F[side]
    with login(side, ACC) as page:
        for gst, v in f["vouchers"].items():
            if not v:
                w.check("c12", ACC, f"a Paid PO payment billed under {gst}", "none in this data", False, kind="info")
                continue
            g = f["pgst"][gst]
            open_po_named(page, side, ACC, "c12", v["po"])
            acc_ = page.get_by_role("button", name=re.compile(r"Payment Details . Refunds"))
            if acc_.count() and acc_.first.get_attribute("aria-expanded") != "true":
                acc_.first.click()
                settle(page, 1500)
            row = page.get_by_role("row").filter(has=page.get_by_title("Download Voucher"))
            row.first.wait_for(timeout=60_000)
            btn = row.first.get_by_title("Download Voucher")
            key = f"voucher-{g['city'].lower()}"
            pdf = catch_pdf(page, "c12", side, ACC, f"{v['po']} › Payment Details / Refunds: Download Voucher on a Paid "
                            f"payment (project GSTIN {gst}, {g['city']}).", btn, key)
            text = pdf_text(pdf)
            SEEN[f"text_{key}_{side}"] = text
            addr_end = f"{g['address']}, {g['city']} - {g['pincode']}"
            old = OLD_ADDR.search(text)
            if side == "after":
                ok = addr_end in text and not old
                w.check("c12", ACC, f"voucher ({g['city']}): the company address is \"{addr_end}\" from Project GST; the old "
                        "typed address is nowhere", f"{'found' if addr_end in text else 'missing'}; old "
                        f"{'found' if old else 'absent'}", ok, kind="must")
            else:
                w.check("c12", ACC, f"voucher ({g['city']}) before: the typed address", (old.group() if old else "") + "; "
                        + join_seen(text, g), True, kind="info")
            # c14: the address ends at the pincode; the state once, on the GSTN | State | Code line.
            gl = re.search(r"GSTN?\s*:?\s*\S*\s*\|\s*State\s*:?\s*([^|]+?)\s*\|\s*Code\s*:?\s*(\d+)", text)
            state_seen = gl.group(1).strip() if gl else None
            want_state = g["state"] if side == "after" else None
            after_pin = re.search(rf"{re.escape(g['pincode'])}\s*,?\s*{re.escape(g['state'])}", text)
            if side == "after":
                w.check("c14", ACC, f"voucher ({g['city']}): the address ends at {g['pincode']}; the State on the GSTN | "
                        f"State | Code line is \"{g['state']}\"", f"state after the pincode: {'yes' if after_pin else 'no'}; "
                        f"GSTN line state {state_seen!r}, code {gl.group(2) if gl else None}",
                        not after_pin and state_seen == want_state, kind="must")
            else:
                w.check("c14", ACC, f"voucher ({g['city']}) before: the GSTN | State | Code line", f"state {state_seen!r}; "
                        f"state after the pincode: {'yes' if after_pin else 'no'}", True, kind="info")
            show_page(page, "c14" if g["city"] == "Noida" else "c12", side, ACC, pdf,
                      f"The voucher downloaded for {v['po']} ({g['city']}), page 1 rendered.", find=g["pincode"],
                      pin_text=f"Company address; GSTN line State {state_seen!r}.", kind="info")
        w.check("c12", ACC, "the Accountant can open each voucher's PO", json.dumps(f["acc_sees_voucher_pos"]),
                all(f["acc_sees_voucher_pos"].values()))


def c12_hod(side: str) -> None:
    f = F[side]
    if not f["hod_letter"]:
        w.check("c12", PMO, "an Equipment Warranty or Completion Certificate", "none in this data", False, kind="info")
        return
    g = f["pgst"][BGL]
    with login(side, PMO) as page:
        for h in f["hod_letter"]:
            title = {"equipment_warranty": "Equipment Warranty", "completion_certificate": "Completion Certificate"}[h["document"]]
            sidebar(page, "HOD Tracker")
            settle(page, 2500)
            card = page.get_by_role("heading", name=h["project_name"].strip(), exact=True)
            card.first.wait_for(timeout=60_000)
            w.step(page, "c12", side, PMO, a.pmo, f"HOD Tracker: open {h['project_name'].strip()}.", click=card)
            settle(page, 3000)
            tab = page.get_by_role("tab", name=re.compile(rf"^{re.escape(h['hod_system'])}\b"))
            if tab.count():
                tab.first.click()
                settle(page, 1500)
            row = page.get_by_role("row").filter(has_text=re.compile(rf"^\s*\d+\s*{re.escape(title)}"))
            row.first.wait_for(timeout=60_000)
            key = f"hod-{h['document'].replace('_', '-')}"
            pdf = catch_pdf(page, "c12", side, PMO, f"Handover Documents › {title}: Download.",
                            row.first.get_by_role("button", name="Download"), key)
            text = pdf_text(pdf)
            m = re.search(r"Corporate Address:\s*(.{0,160}?(?:\d{6}(?:, [A-Za-z ]+?)?))(?=\s|$)", text)
            addr_checks("c12", side, PMO, f"HOD {title} footer", text, g, corporate=True)
            pn = page_of(pdf, "Corporate")
            show_page(page, "c12", side, PMO, pdf, f"{title}: page {pn} of the download, with its Corporate Address "
                      "footer.", find="Corporate", page_no=pn,
                      pin_text=f"Corporate Address: {m.group(1)[:110] if m else 'not found'}", kind="info")
            reg_cin(key)


def c12_commission(side: str) -> None:
    f = F[side]
    g = f["pgst"][BGL]
    with login(side, PMO) as page:
        for kind_, t in (("portrait", f["task_portrait"]), ("landscape", f["task_landscape"])):
            if not t:
                w.check("c12", PMO, f"a Submitted {kind_} commission task", "none in this data", False, kind="info")
                continue
            sidebar(page, "Commission Report Tracker")
            settle(page, 2500)
            card = page.get_by_role("heading", name=t["project_name"].strip(), exact=True)
            card.first.wait_for(timeout=60_000)
            w.step(page, "c12", side, PMO, a.pmo, f"Commission Report Tracker: open {t['project_name'].strip()}.", click=card)
            settle(page, 3000)
            row = page.get_by_role("row").filter(has_text=t["task_name"]).filter(
                has=page.get_by_role("button", name=re.compile("^(Download Report|View report)$")))
            row.first.wait_for(timeout=60_000)
            w.step(page, "c12", side, PMO, a.pmo, f"Task \"{t['task_name']}\" (Submitted, {kind_} template): Download Report (opens the preview).",
                   click=row.first.get_by_role("button", name=re.compile("^(Download Report|View report)$")))
            dlg = page.get_by_role("dialog")
            dl = dlg.first.get_by_role("link", name=re.compile("Download")).or_(
                dlg.first.get_by_role("button", name=re.compile("Download")))
            dl.first.wait_for(timeout=120_000)
            key = f"commission-{kind_}"
            pdf = catch_pdf(page, "c12", side, PMO, f"The report preview: Download.", dl, key)
            page.keyboard.press("Escape")
            settle(page, 800)
            text = pdf_text(pdf)
            m = re.search(r"Corporate Address:\s*(.{0,160}?\d{6}(?:, [A-Za-z ]+?)?)(?=\s|$)", text)
            addr_checks("c12", side, PMO, f"Commission Filled Task ({kind_})", text, g, corporate=True)
            pn = page_of(pdf, "Corporate")
            show_page(page, "c12", side, PMO, pdf, f"The {kind_} report, page {pn}, with its Corporate Address footer.",
                      find="Corporate", page_no=pn, pin_text=f"Corporate Address: {m.group(1)[:110] if m else 'not found'}")
            reg_cin(key)


def server_print(side: str, doctype: str, name: str, fmt: str, key: str) -> Path:
    from playwright.sync_api import sync_playwright
    r = dbn(side, f"print-{key}", SERVER_HTML, json.dumps({"doctype": doctype, "name": name, "format": fmt}))
    pdf = out / "files" / f"{key}-{side}.pdf"
    pdf.parent.mkdir(exist_ok=True)
    src = pdf.with_suffix(".html")
    src.write_text(r["html"])
    subprocess.run(["docker", "cp", "frappe_docker_devcontainer-frappe-1:/tmp/lhw_print.pdf", str(pdf)], check=True)  # Frappe's own PDF
    PDFS[(key, side)] = pdf
    return pdf


def c12_server(side: str) -> None:
    """PO Invoice (no button calls it) and Asset Master Form (only after an assignment, or for the holder signing):
    printed on the server from the env's DB; DB checks only, not a screen."""
    f = F[side]
    g = f["pgst"][BGL]
    if f["poi_bgl"]:
        pdf = server_print(side, "Procurement Orders", f["poi_bgl"], "PO Invoice", "po-invoice-bgl")
        text = html_text(pdf.with_suffix(".html"))
        addr_checks("c12", side, "print", f"PO Invoice of {f['poi_bgl']} (GSTIN {BGL}; printed on the server)", text, g)
        lay = subprocess.run(["pdftotext", "-layout", "-f", "1", "-l", "1", str(pdf), "-"], capture_output=True,
                             text=True).stdout
        lines = [ln.strip() for ln in lay.splitlines() if ln.strip()]
        street = next((k for k, ln in enumerate(lines) if g["address"][:20] in ln or "HSR Layout" in ln), None)
        nxt = lines[street + 1] if street is not None and street + 1 < len(lines) else ""
        cityline = f"{g['city']} - {g['pincode']}, {g['state']}"
        if side == "after":
            w.check("c15", "print", f"PO Invoice header: the street on one line, \"{cityline}\" on the next (server print)",
                    f"line {street}: {lines[street][:90] if street is not None else 'street not found'!r}; next: {nxt[:90]!r}",
                    street is not None and cityline in nxt and cityline not in lines[street], kind="should")
        else:
            w.check("c15", "print", "PO Invoice header (before, server print)", " / ".join(
                ln[:70] for ln in lines[max(0, (street or 0) - 1):(street or 0) + 2]), True, kind="info")
    if f["poi_none"]:
        pdf = server_print(side, "Procurement Orders", f["poi_none"], "PO Invoice", "po-invoice-nogst")
        text = html_text(pdf.with_suffix(".html"))
        missing = "Company address details missing or project GST not set." in text
        gstin_found = re.search(rf"GSTIN:?\s*{BGL}", text)  # (python 3.9: no backslash inside an f-string's braces)
        if side == "after":
            w.check("c12", "print", f"PO Invoice of {f['poi_none']} (no project_gst; server print): the Bengaluru address "
                    f"and \"GSTIN: {BGL}\"", f"\"{new_addr(g)}\" {'found' if has_new_addr(text, g) else 'missing'}; GSTIN "
                    f"{'found' if gstin_found else 'missing'}; old message "
                    f"{'found' if missing else 'absent'}", has_new_addr(text, g) and bool(re.search(rf"GSTIN:?\s*{BGL}", text))
                    and not missing, kind="must")
        else:
            w.check("c12", "print", f"PO Invoice of {f['poi_none']} (no project_gst) before: \"Company address details "
                    "missing or project GST not set.\"", "found" if missing else "absent", missing, kind="info")
    if f["asset"]:
        pdf = server_print(side, "Asset Master", f["asset"]["name"], "Asset Master Form", "asset-form")
        addr_checks("c12", side, "print", f"Asset Master Form of {f['asset']['name']} (server print)",
                    html_text(pdf.with_suffix(".html")), g,
                    corporate=True)
        reg_cin("asset-form")


def c12_after() -> None:
    c12_voucher("after")


def c12_before() -> None:
    c12_voucher("before")


def c12_hod_after() -> None:
    c12_hod("after")


def c12_hod_before() -> None:
    c12_hod("before")


def c12_comm_after() -> None:
    c12_commission("after")


def c12_comm_before() -> None:
    c12_commission("before")


def c12_server_both() -> None:
    for side in ("before", "after"):
        c12_server(side)
    w.status("c15", "not_walked", "PO Invoice has no user path: PODetails.handleDownloadPdf (the only caller of the "
             "\"PO Invoice\" format) is never called, and POPdf's buttons print PO Orders. Checked on a server print of "
             "the same format instead (DB check, see c15's checks)")
    for k in ("po-invoice-bgl", "po-invoice-nogst", "asset-form"):
        if (k, "after") in PDFS:
            d = word_diff(mask_joins(html_text(PDFS[(k, "before")].with_suffix(".html")), F["after"]["pgst"]),
                          mask_joins(html_text(PDFS[(k, "after")].with_suffix(".html")), F["after"]["pgst"]))
            w.check("c12", "print", f"{k} (server print): what differs besides the city/pincode joins", "; ".join(d)[:600]
                    or "nothing", True, kind="info")


def c13_side(side: str) -> None:
    """Procurement Executive: PO Orders / Without Rate (PO page), the PO's Vendor Delivery Challan, Work Orders / Without
    Rate (WO page), Vendor Ledger (vendor page); and c17's on-screen previews."""
    f = F[side]
    g = f["pgst"][BGL]
    po = f["po_plain"]
    with login(side, PROC) as page:
        if po:
            open_po_named(page, side, PROC, "c13", po["name"])
            prev = page.get_by_role("button", name=re.compile(r"^\s*Preview\s*$")).filter(visible=True)
            prev.first.wait_for(timeout=60_000)
            w.step(page, "c17", side, PROC, a.proc, f"{po['name']}: Preview.", click=prev)
            sheet = page.get_by_role("dialog").first
            sheet.wait_for(timeout=30_000)
            settle(page, 2500)
            st = " ".join(sheet.inner_text().split())
            want = new_addr(g)
            addr = sheet.get_by_text(re.compile(re.escape(g["address"][:18])))
            w.check("c17", PROC, f"PO preview (POPdf): the Project GST address for {po['project_gst']}: \"{want}\"",
                    "found" if want in st else f"missing; sheet text near GSTIN: {st[max(0, st.find('GSTIN') - 160):st.find('GSTIN') + 30]!r}",
                    want in st, kind="must" if side == "after" else "info")
            dl = sheet.get_by_role("button", name="Download", exact=True)
            p1 = catch_pdf(page, "c13", side, PROC, f"{po['name']}: the preview sheet shows the company address. Download "
                           "(PO Orders).", dl, "po-orders", pins=[pin(addr.first, "Company address on the preview.", "info")]
                           if addr.count() else [])
            settle(page, 1500)
            p2 = catch_pdf(page, "c13", side, PROC, f"{po['name']}: Download Without Rate.",
                           sheet.get_by_role("button", name="Download Without Rate", exact=True), "po-norate")
            page.keyboard.press("Escape")
            settle(page, 800)
            for key, pdf in (("PO Orders", p1), ("PO Orders Without Rate", p2)):
                text = pdf_text(pdf)
                j = join_seen(pdf_text_kept(pdf), g)
                SEEN[f"join_{key}_{side}"] = j
                w.check("c13", PROC, f"{key} of {po['name']}: the company address join" + (
                    f" is \"{g['city']} - {g['pincode']}, {g['state']}\"" if side == "after" else " (before)"), j,
                    "(new)" in j if side == "after" else True, kind="must" if side == "after" else "info")
                notes = "NOTES & TERMS" in text.upper()
                w.check("c16", PROC, f"{key} of {po['name']} (no notes of either kind): no notes block",
                        "a notes block" if notes else "no block", not notes, kind="must")
            show_page(page, "c13", side, PROC, p1, f"PO Orders of {po['name']}, page 1 rendered.", find=g["city"],
                      pin_text=f"Join: {SEEN['join_PO Orders_' + side]}.")
            # Vendor Delivery Challan: Delivery Notes › the DN's printer icon › Generate PDF.
            if f["dn"]:
                dnacc = page.get_by_role("button", name=re.compile(r"^Delivery Notes"))
                if dnacc.count() and dnacc.first.get_attribute("aria-expanded") != "true":
                    dnacc.first.click()
                    settle(page, 2000)
                # The DN column's buttons have tooltips, no names: Vendor Delivery Challan is the printer-check icon.
                icon = page.locator("button:has(svg.lucide-printer-check)")
                icon.first.wait_for(timeout=60_000)
                w.step(page, "c13", side, PROC, a.proc, f"{po['name']} › Delivery Notes: the Vendor Delivery Challan icon.",
                       click=icon.first)
                dlg = page.get_by_role("dialog").filter(has_text="Vendor Delivery Challan").first
                gen = dlg.get_by_role("button", name=re.compile("Generate PDF"))
                p3 = catch_pdf(page, "c13", side, PROC, "Vendor Delivery Challan dialog: Generate PDF.", gen, "vendor-dc")
                page.keyboard.press("Escape")
                settle(page, 800)
                j = join_seen(pdf_text_kept(p3), g)
                w.check("c13", PROC, "Vendor Delivery Challan: the company address join" + (
                    " is the new one" if side == "after" else " (before)"), j, "(new)" in j if side == "after" else True,
                    kind="must" if side == "after" else "info")
        wo = f["wo"]
        if wo:
            sidebar(page, "Work Orders")
            settle(page, 2000)
            page.get_by_role("button", name=re.compile(r"^All WO\s*\d+$")).first.click()
            settle(page, 2500)
            search_list(page, "Item in WO", "WO ID", r"^Search by WO ID", wo["name"])
            link = page.locator(f"a[href*='/service-requests/{wo['name']}']").first
            link.wait_for(timeout=60_000)
            w.step(page, "c13", side, PROC, a.proc, f"Work Orders › All WO, searched: open {wo['name']}.", click=link)
            settle(page, 3000)
            prev = page.get_by_role("button", name=re.compile(r"^\s*Preview\s*$")).filter(visible=True)
            prev.first.wait_for(timeout=60_000)
            w.step(page, "c17", side, PROC, a.proc, f"{wo['name']}: Preview.", click=prev)
            sheet = page.get_by_role("dialog").first
            sheet.wait_for(timeout=30_000)
            settle(page, 2500)
            st = " ".join(sheet.inner_text().split())
            want = new_addr(g)
            addr = sheet.get_by_text(re.compile(re.escape(g["address"][:18])))
            w.check("c17", PROC, f"WO preview (SRPdf): the Project GST address for {wo['project_gst']}: \"{want}\"",
                    "found" if want in st else "missing", want in st, kind="must" if side == "after" else "info")
            p1 = catch_pdf(page, "c13", side, PROC, f"{wo['name']}: the preview sheet. Download (Work Orders).",
                           sheet.get_by_role("button", name="Download", exact=True), "work-orders",
                           pins=[pin(addr.first, "Company address on the preview.", "info")] if addr.count() else [])
            settle(page, 1500)
            p2 = catch_pdf(page, "c13", side, PROC, f"{wo['name']}: Download Without Rate.",
                           sheet.get_by_role("button", name="Download Without Rate", exact=True), "work-orders-norate")
            page.keyboard.press("Escape")
            settle(page, 800)
            for key, pdf in (("Work Orders", p1), ("Work Orders Without Rate", p2)):
                j = join_seen(pdf_text_kept(pdf), g)
                w.check("c13", PROC, f"{key} of {wo['name']}: the company address join" + (
                    " is the new one" if side == "after" else " (before)"), j, "(new)" in j if side == "after" else True,
                    kind="must" if side == "after" else "info")
            show_page(page, "c13", side, PROC, p1, f"Work Orders of {wo['name']}, page 1 rendered.", find=g["city"],
                      pin_text=f"Join: {join_seen(pdf_text_kept(p1), g)}.")
        v = f["vendor"]
        if v:
            sidebar(page, "Vendors")
            settle(page, 2000)
            page.get_by_placeholder("Search by name...").fill(v["vendor_name"])
            settle(page, 2500)
            link = page.get_by_role("link", name=v["vendor_name"], exact=True).or_(
                page.locator(f"a[href*='{v['name']}']"))
            link.first.wait_for(timeout=60_000)
            w.step(page, "c13", side, PROC, a.proc, f"Vendors, searched: open {v['vendor_name']}.", click=link)
            settle(page, 3000)
            tab = click_label(page, "Vendor Ledger")
            w.step(page, "c13", side, PROC, a.proc, "Open the Vendor Ledger tab.", click=tab)
            settle(page, 4000)
            btn = page.get_by_role("button", name=re.compile(r"Download PDF"))
            btn.first.wait_for(timeout=60_000)
            p = catch_pdf(page, "c13", side, PROC, "Vendor Ledger: Download PDF.", btn, "vendor-ledger")
            j = join_seen(pdf_text_kept(p), g)
            w.check("c13", PROC, "Vendor Ledger: the company address join" + (" is the new one" if side == "after" else
                    " (before)"), j, "(new)" in j if side == "after" else True, kind="must" if side == "after" else "info")
            show_page(page, "c13", side, PROC, p, "Vendor Ledger, page 1 rendered.", find=g["city"], pin_text=f"Join: {j}.")


def c13_after() -> None:
    c13_side("after")


def c13_before() -> None:
    c13_side("before")


def c13_compare() -> None:
    for key in ("po-orders", "po-norate", "vendor-dc", "work-orders", "work-orders-norate", "vendor-ledger"):
        diff_check("c13", key)
    w.check("c13", "print", "Project Snag, Generate RFQ, Milestone Report, DPR Project Target, Project Work Plan, Material "
            "Plan, Cashflow Plan, Design Tracker, Commission Report, PO Delivery History, Vendor Material / Work Orders, "
            "SR Invoice and WO Generated Invoice", "not printed in this walk: the fixture diff shows the same one-line "
            "join change in each; this walk printed the PO, WO, Delivery Challan and Vendor Ledger formats", True,
            kind="info")


def c16_side(side: str) -> None:
    """Add a note on a fresh PO through the PO screen, then print PO Orders and Without Rate; the PO with old text notes
    and one with note_points from the data."""
    f = F[side]
    note = f"Walk note {RUN}: deliver to gate two"
    with login(side, PROC) as page:
        po = f["po_fresh"]  # a Delivered Bengaluru PO with no notes yet: a note is added on the PO screen, then printed
        if po:
            open_po_named(page, side, PROC, "c16", po["name"])
            acc_ = page.get_by_role("button", name=re.compile(r"Payment Details . Refunds"))
            if acc_.count() and acc_.first.get_attribute("aria-expanded") != "true":
                acc_.first.click()
                settle(page, 1500)
            head = page.get_by_role("heading", name=re.compile(r"Nirmaan GST for Billing & Notes"))
            head.first.wait_for(timeout=60_000)
            edit = head.first.locator("xpath=..").get_by_role("button", name="Edit")
            w.step(page, "c16", side, PROC, a.proc, f"{po['name']} › Payment Details / Refunds › Nirmaan GST for Billing & "
                   "Notes: Edit.", click=edit)
            dlg = page.get_by_role("dialog").filter(has_text="Create Note Points").first
            dlg.wait_for(timeout=30_000)
            dlg.get_by_placeholder("Type a new note...").fill(note)
            dlg.get_by_role("button", name="Add", exact=True).click()
            page.wait_for_timeout(600)
            save = dlg.get_by_role("button", name="Save", exact=True)
            w.step(page, "c16", side, PROC, a.proc, f"A note typed and added: \"{note}\". Save.", click=save,
                   pins=[pin(dlg.get_by_text(note).first, "The note in Notes Preview.", "info")])
            t = toast_text(page, 30_000)
            settle(page, 2000)
            saved = dbn(side, "po-notes", READ_NOTES, po["name"])
            w.check("c16", PROC, f"the note is saved in {po['name']}'s note_points", f"toast \"{t[:60]}\"; note_points "
                    f"{saved.get('note_points')}", note in str(saved.get("note_points")), kind="must")
            res = po_sheet_downloads(page, side, PROC, "c16", po["name"], "notes-fresh")
            for fmt, pdf in res.items():
                text = pdf_text(pdf)
                block = "NOTES & TERMS" in text.upper()
                m = re.search(r"NOTES & TERMS:?\s*(?:1\.?\s*)?(.{0,80})", text, re.I)
                if side == "after":
                    w.check("c16", PROC, f"{fmt} of {po['name']}: a NOTES & TERMS block listing \"{note}\", numbered",
                            f"block {'shown' if block else 'missing'}; {m.group(0)[:100] if m else ''!r}",
                            block and note in text, kind="must")
                else:
                    w.check("c16", PROC, f"{fmt} of {po['name']} (before): no notes block; the note is not printed",
                            f"block {'shown' if block else 'missing'}; note {'printed' if note in text else 'not printed'}",
                            note not in text, kind="info")
            pn = page_of(res["PO Orders"], "NOTES") if side == "after" else 1
            show_page(page, "c16", side, PROC, res["PO Orders"], f"PO Orders of {po['name']}, page {pn} rendered.",
                      find="NOTES" if side == "after" else None, page_no=pn,
                      pin_text="NOTES & TERMS: the note added on the PO screen, numbered 1.")
        for k, label in (("po_np", "note_points from the data"), ("po_txt", "old text in notes")):
            po = f[k]
            if not po:
                w.check("c16", PROC, f"a PO the Procurement Executive sees with {label}", "none in this data", False,
                        kind="info")
                continue
            open_po_named(page, side, PROC, "c16", po["name"])
            res = po_sheet_downloads(page, side, PROC, "c16", po["name"], f"notes-{k}")
            if k == "po_np":
                notes = [n.get("note") for n in (json.loads(po["note_points"]).get("list") or []) if n.get("note")]
            else:
                notes = [" ".join(po["notes"].split())[:40]]
            for fmt, pdf in res.items():
                text = pdf_text(pdf)
                got = [n for n in notes if " ".join(n.split()) in text]
                if k == "po_txt" or side == "after":
                    w.check("c16", PROC, f"{fmt} of {po['name']} ({label}): prints {notes}", f"printed {got}",
                            len(got) == len(notes), kind="must")
                else:
                    w.check("c16", PROC, f"{fmt} of {po['name']} ({label}), before: not printed", f"printed {got}",
                            not got, kind="info")
            pn = page_of(res["PO Orders"], "NOTES")
            show_page(page, "c16", side, PROC, res["PO Orders"], f"PO Orders of {po['name']} ({label}), page {pn}.",
                      find="NOTES", page_no=pn, pin_text=f"Notes block ({label}).")


def c16_after() -> None:
    c16_side("after")


def c16_before() -> None:
    c16_side("before")


def c17_note() -> None:
    w.check("c17", "code", "the changed fallback (no Project GST record matches the document's GSTIN)",
            "not walked: every PO and WO in the data has a GSTIN with a Project GST record (or none, where the Preview "
            "button is disabled on the WO page); the fallback only runs when no record matches", True, kind="info")



# ---------------------------------------------------------------- c18 HOD zones

PICK_ZONE_DOC = r"""
import json, sys, frappe
r = frappe.db.sql('''select d.name, d.document, d.project, p.project_name, d.hod_system, d.form_data::text fd from "tabProject HOD Document" d
    join "tabProjects" p on p.name=d.project where d.document in ('key_list','attic_stock_list') and d.disabled=0
    and coalesce(d.form_data::text,'') not like '%%zoneWise%%' order by (d.document='key_list') desc, d.modified desc limit 1''', as_dict=1)
x = r[0] if r else None
if x:
    x["title"] = {"key_list": "Key List", "attic_stock_list": "Attic Stock List"}[x["document"]]
    x["form"] = json.loads(x.pop("fd") or "{}") if isinstance(x.get("fd"), str) else {}
    frappe.set_user(sys.argv[1])
    x["pmo_sees"] = len(frappe.get_list("Project HOD Document", filters={"name": x["name"]}))
print("JSON " + json.dumps(x, default=str))
"""

READ_HOD_FORM = r"""
import json, sys, frappe
fd = frappe.db.sql('''select form_data::text fd from "tabProject HOD Document" where name=%s''', (sys.argv[1],))[0][0]
print("JSON " + json.dumps({"form": json.loads(fd) if fd else {}}, default=str))
"""


def open_hod_project(page, side: str, cid: str, doc: dict) -> None:
    sidebar(page, "HOD Tracker")
    settle(page, 2500)
    card = page.get_by_role("heading", name=doc["project_name"].strip(), exact=True)
    card.first.wait_for(timeout=60_000)
    w.step(page, cid, side, PMO, a.pmo, f"HOD Tracker: open {doc['project_name'].strip()}.", click=card)
    settle(page, 3000)
    tab = page.get_by_role("tab", name=re.compile(rf"^{re.escape(doc['hod_system'])}\b"))
    if tab.count():
        tab.first.click()
        settle(page, 1500)


def c18_side(side: str) -> None:
    doc = dbn(side, "hod-zone-doc", PICK_ZONE_DOC, a.pmo)
    if not doc:
        w.status("c18", "not_walked", f"no Key List / Attic Stock List row without zones in the {side} env's data")
        return
    T = doc["title"]
    w.check("c18", PMO, f"the PMO can see {T} {doc['name']} ({doc['project_name'].strip()})", str(doc["pmo_sees"]),
            doc["pmo_sees"] == 1)
    with login(side, PMO) as page:
        open_hod_project(page, side, "c18", doc)
        row = page.get_by_role("row").filter(has_text=re.compile(rf"^\s*\d+\s*{re.escape(T)}")).first
        row.wait_for(timeout=60_000)
        edit = row.get_by_role("button", name=re.compile(r"^(Edit|View)$"))
        w.step(page, "c18", side, PMO, a.pmo, f"{T}: Edit.", click=edit)
        dlg = page.get_by_role("dialog").first
        dlg.wait_for(timeout=30_000)
        settle(page, 1500)
        addz = dlg.get_by_role("button", name="Add Zone")
        title = dlg.get_by_role("heading").first
        if side == "before":
            w.check("c18", PMO, f"before: the {T} form has no Add Zone", str(addz.count()), addz.count() == 0,
                    kind="info")
            w.step(page, "c18", side, PMO, a.pmo, f"Before: the {T} form, one sheet per document, no Add Zone.",
                   pins=[pin(title, "No zone strip, no Add Zone.", "info")])
            page.keyboard.press("Escape")
            return
        line = dlg.get_by_text(re.compile(r"^Fill this document once per zone \(floor, block or area\) when the site needs it\.$"))
        w.check("c18", PMO, "the form shows Add Zone and the line under it", f"Add Zone {addz.count()}, line {line.count()}",
                addz.count() == 1 and line.count() == 1, kind="must")
        w.step(page, "c18", side, PMO, a.pmo, f"After: the {T} form has Add Zone, with \"Fill this document once per "
               "zone…\". Click Add Zone.", click=addz,
               pins=[pin(line.first if line.count() else title, "The line beside Add Zone.",
                         "info" if line.count() else "must", "seen")])
        zd = page.get_by_role("dialog").filter(has_text="Add another zone").first
        zd.wait_for(timeout=30_000)
        ren = zd.locator("#rename-current-zone")
        has_ren = ren.count() == 1
        if has_ren:
            ren.fill("Ground Floor")
        zd.get_by_label("New zone name 1").fill("First Floor")
        conf = zd.get_by_role("button", name="Add zone", exact=True)
        w.check("c18", PMO, "Add another zone offers \"Rename this zone\" (the current zone is still \"Zone 1\")",
                "shown" if has_ren else "missing", has_ren, kind="should")
        w.step(page, "c18", side, PMO, a.pmo, "Add another zone: the current zone renamed Ground Floor, a new zone First "
               "Floor. Add zone.", click=conf,
               pins=[pin(ren if has_ren else zd.get_by_label("New zone name 1"), "Ground Floor (was Zone 1).", "info")])
        settle(page, 1000)
        two = dlg.get_by_text("2 zones. Each zone prints as its own sheet.", exact=True)
        ff = dlg.get_by_text("First Floor", exact=True)
        gf = dlg.get_by_text("Ground Floor", exact=True)
        w.check("c18", PMO, "two zone tabs, Ground Floor and First Floor, and \"2 zones. Each zone prints as its own sheet.\"",
                f"Ground Floor {gf.count()}, First Floor {ff.count()}, line {two.count()}",
                gf.count() >= 1 and ff.count() >= 1 and two.count() == 1, kind="must")
        done = dlg.get_by_role("button", name="Mark as Done")
        w.step(page, "c18", side, PMO, a.pmo, "Two zones; First Floor open on an empty form. Mark as Done.", click=done,
               pins=[pin(two.first if two.count() else title, "2 zones, one sheet each.", "info" if two.count() else "must",
                         "seen"),
                     pin(gf.first if gf.count() else title, "Zone tabs.", "info")])
        dlg.wait_for(state="hidden", timeout=60_000)
        settle(page, 2000)
        end = dbn(side, "hod-zone-saved", READ_HOD_FORM, doc["name"])["form"]
        zones = end.get("zones") or []
        labels = [z.get("label") for z in zones]
        w.check("c18", "data", "saved as zoneWise true with zones [Ground Floor, First Floor]",
                f"zoneWise {end.get('zoneWise')!r}, zones {labels}", end.get("zoneWise") is True and
                labels == ["Ground Floor", "First Floor"], kind="must")
        start = doc["form"]
        z1 = zones[0] if zones else {}
        lost = [k for k, v in start.items() if v not in (None, "", [], {}) and z1.get(k, end.get(k)) != v]
        w.check("c18", "data", f"zone 1 (Ground Floor) keeps every entry the {T} had",
                f"keys before: {sorted(start)}; differing in zone 1: {lost or 'none'}", not lost, kind="must")
        dl = page.get_by_role("row").filter(has_text=re.compile(rf"^\s*\d+\s*{re.escape(T)}")).first.get_by_role(
            "button", name="Download")
        with page.expect_download(timeout=180_000) as d:
            w.step(page, "c18", side, PMO, a.pmo, f"{T}: Download.", click=dl)
        pdf = out / "files" / f"key-list-zones-{side}.pdf"
        pdf.parent.mkdir(exist_ok=True)
        d.value.save_as(str(pdf))
        info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
        pages = int(re.search(r"Pages:\s+(\d+)", info).group(1))
        per = [" ".join(subprocess.run(["pdftotext", "-f", str(k), "-l", str(k), str(pdf), "-"], capture_output=True,
                                       text=True).stdout.split()) for k in range(1, pages + 1)]
        p_gf = next((k + 1 for k, t in enumerate(per) if "ZONE" in t and "Ground Floor" in t), None)
        p_ff = next((k + 1 for k, t in enumerate(per) if "ZONE" in t and "First Floor" in t), None)
        w.check("c18", "print", "the print: a sheet per zone, each with a ZONE row naming it, First Floor on a later page",
                f"{pages} pages; ZONE Ground Floor on page {p_gf}, ZONE First Floor on page {p_ff}",
                bool(p_gf and p_ff and p_ff > p_gf), kind="must")
        show_page(page, "c18", side, PMO, pdf, f"The downloaded {T}, page {p_gf or 1} of {pages}: zone Ground Floor.",
                  find="ZONE", pin_text="ZONE: Ground Floor.", page_no=p_gf or 1)
        if p_ff:
            show_page(page, "c18", side, PMO, pdf, f"Page {p_ff} of {pages}: zone First Floor, its own sheet.",
                      find="ZONE", pin_text="ZONE: First Floor.", page_no=p_ff)


def c18_after() -> None:
    c18_side("after")


def c18_before() -> None:
    c18_side("before")


# ---------------------------------------------------------------- c19 Procurement tab, c20 Actions vs Type

TAB = {
    "recon": re.compile(r"^Payment Done . Reconciliation Pending"),
    "done": re.compile(r"^Payment Done . Reconciliation Done"),
    "byme": re.compile(r"^Payment Raised By Me"),
    "new": re.compile(r"^Payment need to paid"),
    "all": re.compile(r"^All Payments"),
}


def tab_btn(page, key: str):
    return page.get_by_role("button", name=TAB[key]).filter(visible=True)


def c15_show() -> None:
    """PO Invoice has no screen that prints it: show page 1 of the server prints (c12_server_both made them)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p_:
        b_ = p_.chromium.launch()
        page = b_.new_context().new_page()  # show_page opens its tab in page.context
        for side in ("before", "after"):
            f = F[side]
            pdf = PDFS.get(("po-invoice-bgl", side))
            if pdf:
                show_page(page, "c15", side, ACC, pdf, f"PO Invoice of {f['poi_bgl']} (GSTIN {BGL}), page 1: a server print "
                          "of the format (no screen in the app prints it).", find="Bengaluru" if side == "after" else "Bangalore",
                          pin_text=("Street on one line, \"Bengaluru - 560102, Karnataka\" on the next." if side == "after"
                                    else "Before: the typed-in address."))
            pdf = PDFS.get(("po-invoice-nogst", side))
            if pdf:
                show_page(page, "c15", side, ACC, pdf, f"PO Invoice of {f['poi_none']} (the PO has no project GST), page 1: "
                          "server print.", find="Bengaluru" if side == "after" else "missing",
                          pin_text=("No GSTIN on the PO: the Bengaluru Project GST address." if side == "after"
                                    else "Before: \"Company address details missing or project GST not set.\""))
        b_.close()


def c19_side(side: str) -> None:
    with login(side, PROC) as page:
        sidebar(page, "Project Payment & Expense")
        settle(page, 3000)
        shown = {k: tab_btn(page, k).count() for k in ("recon", "done", "byme", "new")}
        landing = re.search(r"[?&]tab=([^&]+)", page.url)
        landing = landing.group(1) if landing else "(no tab in the URL)"
        if side == "before":
            w.check("c19", PROC, "before: no Reconciliation Pending tab for Procurement", str(shown), shown["recon"] == 0,
                    kind="info")
            w.step(page, "c19", side, PROC, a.proc, "Before: Project Payment & Expense as a Procurement Executive.",
                   pins=[pin(tab_btn(page, "done").first, f"Tabs: {shown}; landed on {landing}.", "info")])
            return
        w.check("c19", PROC, "tabs: Reconciliation Pending, Reconciliation Done, Payment Raised By Me (no Payment need to paid)",
                str(shown), shown["recon"] == 1 and shown["done"] == 1 and shown["byme"] == 1 and shown["new"] == 0,
                kind="must")
        w.check("c19", PROC, "still lands on Reconciliation Done", landing, "done" in landing.lower() and
                "pending" not in landing.lower(), kind="should")
        w.step(page, "c19", side, PROC, a.proc, f"After: three tabs; the page landed on {landing}. Open Payment Done / "
               "Reconciliation Pending.", click=tab_btn(page, "recon").first,
               pins=[pin(tab_btn(page, "recon").first, "New for Procurement.", "info")])
        settle(page, 4000)
        rows = page.locator("tbody tr").filter(has=page.locator("td")).count()
        heads = [t.strip() for t in page.locator("thead th").all_inner_texts()]
        acts = page.get_by_role("button", name=re.compile(r"^(Mark Reconciled|Revert)$")).count()
        w.check("c19", PROC, "view-only: no Actions column, no Mark Reconciled / Revert",
                f"{rows} rows; Actions header {'shown' if any(h == 'Actions' for h in heads) else 'absent'}; "
                f"Mark Reconciled/Revert buttons {acts}", not any(h == "Actions" for h in heads) and acts == 0, kind="must")
        w.check("c19", PROC, "the tab lists rows (server already let Procurement read them)", str(rows), rows > 0,
                kind="should")
        first = page.locator("thead th").first
        w.step(page, "c19", side, PROC, a.proc, f"Reconciliation Pending as Procurement: {rows} rows, no Actions column.",
               pins=[pin(first, f"Columns: {', '.join(h for h in heads if h)[:150]}", "info")])


def c19_after() -> None:
    c19_side("after")


def c19_before() -> None:
    c19_side("before")


# Per row: how far the Actions cell's buttons reach past the Actions cell's right edge (into the next column).
OVERLAP = """() => {
  const heads = [...document.querySelectorAll('thead th')];
  const iA = heads.findIndex(h => h.innerText.trim() === 'Actions');
  const iT = heads.findIndex(h => h.innerText.trim() === 'Type');
  if (iA < 0) return {err: 'no Actions column', heads: heads.map(h => h.innerText.trim())};
  let worst = -1e9, rows = 0, at = null;
  for (const tr of document.querySelectorAll('tbody tr')) {
    const td = tr.children[iA]; if (!td) continue;
    const btns = [...td.querySelectorAll('button')]; if (!btns.length) continue;
    rows++;
    const right = Math.max(...btns.map(b => b.getBoundingClientRect().right));
    const nxt = tr.children[iA + 1];
    const limit = nxt ? nxt.getBoundingClientRect().left : td.getBoundingClientRect().right;
    const o = right - limit;
    if (o > worst) { worst = o; const r = td.getBoundingClientRect(); at = {x: r.left, y: r.top, w: right - r.left, h: r.height}; }
  }
  return {rows, worst: Math.round(worst), at, iA, iT, next: heads[iA + 1] ? heads[iA + 1].innerText.trim() : null};
}"""


def c20_tab(page, side: str, key: str, label: str) -> None:
    w.step(page, "c20", side, ADMIN, a.admin, f"Switch to {label}.", click=tab_btn(page, key).first)
    settle(page, 4000)
    r = page.evaluate(OVERLAP)
    if r.get("err") or not r.get("rows"):
        w.check("c20", ADMIN, f"{label}: rows with Actions to measure", str(r)[:200], False, kind="info")
        return
    ok = r["worst"] <= 0
    msg = (f"{label}: buttons reach {r['worst']} px past the Actions cell into \"{r['next']}\" (worst of {r['rows']} rows)"
           if r["worst"] > 0 else f"{label}: buttons end {-r['worst']} px inside the Actions cell (all {r['rows']} rows)")
    if side == "after":
        w.check("c20", ADMIN, f"{label}, opened after another tab: no Actions button reaches into the next column",
                msg, ok, kind="must")
    else:
        w.check("c20", ADMIN, f"before: {label} opened after another tab", msg, True, kind="info")
    at = r["at"]
    box = {"x": round(at["x"]) - 3, "y": round(at["y"] + page.evaluate("window.scrollY")) - 3,
           "w": round(at["w"]) + 6, "h": round(at["h"]) + 6} if at else None
    w.step(page, "c20", side, ADMIN, a.admin, f"{label}: the widest Actions cell, measured.",
           pins=[pin(box, msg, "info" if ok or side == "before" else "must", "seen")] if box else [])


def c20_side(side: str) -> None:
    with login(side, ADMIN) as page:
        sidebar(page, "Project Payment & Expense")
        settle(page, 3000)
        # The bug needs a NARROW first tab: the table kept the widths of the tab it mounted on. All Payments' Actions
        # column is ~104 px; Reconciliation Pending's buttons need ~130-226 px.
        w.step(page, "c20", side, ADMIN, a.admin, "Project Payment & Expense as Admin: start on All Payments (a narrow "
               "Actions column).", click=tab_btn(page, "all").first)
        settle(page, 3000)
        c20_tab(page, side, "recon", "Payment Done / Reconciliation Pending")
        c20_tab(page, side, "done", "Payment Done / Reconciliation Done")
        if side == "after":
            mr = page.get_by_role("button", name="Mark Reconciled")
            tab_btn(page, "recon").first.click()
            settle(page, 3000)
            cls = mr.first.get_attribute("class") or "" if mr.count() else ""
            w.check("c20", ADMIN, "Mark Reconciled is compact (text-xs, px-2), like Upload Inv",
                    cls[:120] or "no Mark Reconciled on the tab", "text-xs" in cls and "px-2" in cls, kind="should")


def c20_after() -> None:
    c20_side("after")


def c20_before() -> None:
    c20_side("before")


# ---------------------------------------------------------------- run


def guarded(cid: str, fn) -> None:
    """One try, no retry (one run, no fix loop): a failure is saved with a screenshot of where it stopped."""
    steps, checks = len(w.data["steps"]), len(w.data["checks"])
    CUR["cid"] = cid
    try:
        fn()
    except Exception as e:
        traceback.print_exc()
        w.check(cid, "walk", f"{fn.__name__} runs to its end", f"stopped: {type(e).__name__}: "
                f"{str(e).splitlines()[0][:200]}", False, kind="must")
        w.status(cid, "failed", f"walk stopped in {fn.__name__}: {type(e).__name__}: {str(e).splitlines()[0][:160]}")
        STOPPED.add(cid)


STOPPED: set = set()
PLAN = [("c8", c8_before), ("c8", c8_after), ("c8", c8_npe), ("c8", c8_paydone_only), ("c10", c10_before),
        ("c1", c1_before), ("c1", c1_after), ("c2", c2_before), ("c2", c2_after), ("c4", c4_before), ("c4", c4_after),
        ("c5", c5_before), ("c5", c5_after), ("c6", c67_before), ("c6", c67_after),
        ("c3", c3_before), ("c3", c3_after),
        ("c12", c12_before), ("c12", c12_after), ("c12", c12_hod_before), ("c12", c12_hod_after),
        ("c12", c12_comm_before), ("c12", c12_comm_after),
        ("c13", c13_before), ("c13", c13_after), ("c16", c16_before), ("c16", c16_after),
        ("c19", c19_before), ("c19", c19_after), ("c20", c20_before), ("c20", c20_after),
        ("c18", c18_before), ("c18", c18_after),
        ("c7", c7_compare), ("c13", c13_compare), ("c12", c12_server_both), ("c15", c15_show), ("c17", c17_note)]


def side_of(fn) -> str:
    n = fn.__name__
    if n.endswith("_before"):
        return "before"
    if n.endswith("_after") or n in ("c8_npe", "c8_paydone_only"):
        return "after"
    return "none"  # DB only: both sides


ORDER = {"before": 0, "after": 1, "none": 2}
PLAN = sorted(PLAN, key=lambda x: ORDER[side_of(x[1])])  # stable: keeps the order within a side
SERVED = {"side": None}


def serve_only(side: str) -> None:
    """One vite lane on this Mac: stop the other env and serve this one."""
    if side == "none" or SERVED["side"] == side:
        return
    other = "after" if side == "before" else "before"
    if a.before:
        subprocess.run([DEVENV, "stop", ENVS[other]], capture_output=True, text=True, timeout=300)
    print(f"== serving {ENVS[side]} ({side})", flush=True)
    res = subprocess.run([DEVENV, "serve", ENVS[side], "--wait"], capture_output=True, text=True, timeout=900)
    if res.returncode != 0:
        sys.exit(f"walk: could not serve {ENVS[side]}:\n{res.stdout[-800:]}\n{res.stderr[-800:]}")
    SERVED["side"] = side
    # Warm up vite: the first page load of a freshly served env compiles the app and can pass Playwright's 30 s.
    from drive import base_url
    import urllib.request
    for path in ("/login", "/"):
        try:
            urllib.request.urlopen(base_url(ENVS[side]) + path, timeout=300).read()
        except Exception as e:
            print(f"warm-up {path}: {e}", flush=True)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p_:
        b_ = p_.chromium.launch()
        try:
            b_.new_page().goto(base_url(ENVS[side]) + "/login", timeout=300_000, wait_until="load")
        except Exception as e:
            print(f"warm-up browser: {e}", flush=True)
        b_.close()


for cid, fn in PLAN:
    if fn.__name__ in a.only or (fn is not c8_paydone_only and (not a.only or cid in a.only)):
        print(f"== {cid} {fn.__name__}", flush=True)
        serve_only(side_of(fn))
        guarded(cid, fn)

for c in w.data["changes"]:
    if c["id"] in STOPPED or (c["status"] == "not_walked" and c["reason"]):
        continue
    if not any(x["change"] == c["id"] for x in w.data["steps"] + w.data["checks"]):
        continue
    bad = [k for k in w.data["checks"] if k["change"] == c["id"] and not k["ok"] and k["kind"] == "must"]
    musts = [p for s in w.data["steps"] if s["change"] == c["id"] for p in s["pins"] if p["kind"] == "must"]
    w.status(c["id"], "failed" if bad or musts else "seen",
             "; ".join(f"{k['role']}: expected {k['expect']}, saw {k['seen']}" for k in bad)[:600])
print(w.save())
