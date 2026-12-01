"""Walk branch fixes/30-11 (three fixes, no PR yet) on its env and on an env of develop at the branch's base.

  1 · msme     New / Edit Vendor: the MSME certificate can be removed again; the CURRENT link names the file just
               uploaded; Replace keeps the MSME ID (amber warning) when the read finds none; the hidden picker
               input no longer scrolls the app frame.            (b3602f804)
  2 · deposit  A Security Deposit cheque saves with no Cheque/Payment Date; a Payment cheque still needs one.
                                                                    (2f40ba23e)
  3 · export   Project › Financials › Project Invoices gets an Export button, with the sidebar Project Invoices
               sheet's 9 columns; the sheet's own Export drops its empty "actions" column.   (c574a0e0a)

    python3 .claude/skills/pr-walk/bin/walk_branch_fixes_30_11.py <out dir> --after <env> --before <env> \
        --admin <email> --pe <email> --acc <email> --data-note <text> [--password <pw>] [--one-lane] [fn ...]

Records are picked by query at the start (FACTS, saved under db/). The after env is written to: one vendor gets an
MSME certificate and loses it again, and one Security Deposit cheque is added (its number is new on every run).
The before env is never saved to.
"""

from __future__ import annotations

import argparse
import csv
import html
import io
import json
import random
import re
import subprocess
import sys
import time
import traceback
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
ap.add_argument("--before", required=True)
ap.add_argument("--admin", required=True)
ap.add_argument("--pe", required=True, help="a Procurement Executive")
ap.add_argument("--acc", required=True, help="an Accountant")
ap.add_argument("--password", default="WalkPw-Fx3011")
ap.add_argument("--data-note", required=True)
ap.add_argument("--one-lane", action="store_true")
a = ap.parse_args()
ENVS = {"after": a.after, "before": a.before}
out = Path(a.out)
VIEW = {"width": 1366, "height": 860}

w = Walk(out, pr={"number": "fixes/30-11", "title": "Three fixes: MSME Remove, undated deposit cheques, "
                  "Project Invoices tab Export", "url": "", "author": "", "head": "3342aa381", "base": "1434d6262"},
         envs=ENVS, data_note=a.data_note)

w.change("msme", "1 · Vendor MSME certificate: Remove, file name, Replace keeps the ID",
         "New / Edit Vendor › MSME Details: \"Remove\" after CURRENT clears the certificate, the MSME ID and the read "
         "data, and the picker goes back to \"Upload MSME Certificate\"; on Edit, Update then clears the vendor's MSME "
         "fields. After an upload the CURRENT link shows the uploaded file's name (a certificate saved earlier still "
         "reads \"View Certificate\"). Replace keeps the MSME ID until the read finds a new one; when it finds none, the "
         "old ID stays with an amber warning. The hidden file input no longer scrolls the app frame when focused.")
w.change("deposit", "2 · Security Deposit cheque without a Cheque/Payment Date",
         "PO page › Cheques issued for this PO › Add Security Deposit Cheque: no red asterisk on Cheque/Payment Date "
         "and the cheque saves without one; the card and the Cheque Tracker show \"--\"; its Edit opens with the date "
         "empty and saves. A Payment cheque still needs the date (server rule header_problem).")
w.change("export", "3 · Export on Project › Financials › Project Invoices",
         "An Export button next to Add Invoice writes a CSV of every invoice of the project "
         "(<Project Name>_Project_Invoices_<timestamp>.csv) with the sidebar sheet's 9 columns: Invoice No, Project, "
         "Customer, Project GST, Invoice (Excl. GST), Invoice (Incl. GST), Inflows, Date, Created By — the same rows "
         "the sheet's Export writes. Every role that opens the tab can export. The sheet's own Export no longer writes "
         "an empty 10th \"actions\" column for Admin / Accountant, and (3342aa381) writes the inflows of every invoice, "
         "not only those on its visible page.")

COLS = ["Invoice No", "Project", "Customer", "Project GST", "Invoice (Excl. GST)", "Invoice (Incl. GST)", "Inflows",
        "Date", "Created By"]

# ---------------------------------------------------------------- facts from the env DB

FACTS = r'''
import json, sys
import frappe
from nirmaan_stack.services.cheques import rules
a = json.loads(sys.argv[1])
S = lambda q, *p: frappe.db.sql(q, p, as_dict=1)
f = {}
# A vendor with no MSME yet, the same on both envs: the oldest Material vendor with a GST and a PAN (the walk adds a
# certificate and takes it off again on the after env, so a rerun picks the same one).
f["vendor"] = S("""select name, vendor_name, coalesce(msme_id,'') msme_id, coalesce(msme_attachment,'') msme_attachment
    from "tabVendors" where vendor_type='Material' and coalesce(vendor_gst,'')!='' and coalesce(vendor_pan,'')!=''
    and coalesce(msme_attachment,'')='' and coalesce(msme_id,'')='' order by creation desc limit 1""")[0]
# A PO the Procurement Executive can see, with a vendor, delivered: newest first.
f["pe_projects"] = [r.for_value for r in S("""select for_value from "tabUser Permission" where "user"=%s and allow='Projects'""", a["pe"])]
f["po"] = S("""select name, vendor, vendor_name, project, status from "tabProcurement Orders"
    where project in %s and status='Delivered' and coalesce(vendor,'')!=''
    order by creation desc limit 1""", tuple(f["pe_projects"]))[0]
frappe.set_user(a["pe"])
f["pe_sees_po"] = len(frappe.get_list("Procurement Orders", filters={"name": f["po"]["name"]}))
frappe.set_user("Administrator")
# Projects for the export: the one with the most invoices, and the one whose invoice has an inflow.
def invs(project):
    rows = S("""select i.name, i.invoice_no, i.amount, i.amount_excl_gst, i.invoice_date, i.owner, i.project_gst,
        p.project_name, c.company_name, coalesce(nu.full_name, '') owner_name
        from "tabProject Invoices" i join "tabProjects" p on p.name=i.project
        left join "tabCustomers" c on c.name=i.customer left join "tabNirmaan Users" nu on nu.name=i.owner
        where i.project=%s order by i.invoice_date desc""", project)
    for r in rows:
        r["inflows"] = S("""select name, amount, utr, payment_date from "tabProject Inflows" where invoice=%s""", r["name"])
    return rows
big = S("""select project, count(*) n from "tabProject Invoices" group by 1 order by 2 desc limit 1""")[0]
inflow = S("""select i.project, count(*) n from "tabProject Invoices" i join "tabProject Inflows" f on f.invoice=i.name
    group by 1 order by 2 desc limit 1""")
f["big"] = {"project": big.project, "invoices": invs(big.project)}
f["inflow"] = {"project": inflow[0].project, "invoices": invs(inflow[0].project)} if inflow else None
f["total_invoices"] = frappe.db.count("Project Invoices")
for u in ("admin", "acc"):
    frappe.set_user(a[u])
    f["sees_" + u] = len(frappe.get_list("Project Invoices", filters={"project": big.project}))
    frappe.set_user("Administrator")
# The server rule, on this env's code: a deposit and a Payment cheque with no date.
h = rules.ChequeHeader(bank=rules.ICICI_BANK, bank_name=None, cheque_no="000760", cheque_date=None, amount=1000.0,
                       vendor="V", payee_name=None, description=None, attachment="sd.jpg")
f["rule_deposit"] = rules.header_problem(h, line_count=0, photo_required=True, cheque_type=rules.CHEQUE_TYPE_SECURITY_DEPOSIT)
f["rule_payment"] = rules.header_problem(h, line_count=1, photo_required=True, cheque_type=rules.CHEQUE_TYPE_PAYMENT)
fld = frappe.get_meta("Cheques").get_field("cheque_date")
f["cheque_date_field"] = {"reqd": fld.reqd, "mandatory_depends_on": fld.mandatory_depends_on}
f["payment_cheques_editable_header"] = frappe.db.count("Cheques", {"cheque_type": "Payment", "status": "Approval Pending"})
print("JSON " + json.dumps(f, default=str))
'''

READ_VENDOR = r'''
import json, sys, frappe
v = frappe.db.get_value("Vendors", sys.argv[1], ["msme_id", "msme_attachment"], as_dict=1)
print("JSON " + json.dumps(v, default=str))
'''

READ_CHEQUE = r'''
import json, sys, frappe
rows = frappe.db.sql("""select name, cheque_no, cheque_type, status, cheque_date, amount, vendor, owner
    from "tabCheques" where cheque_no=%s""", (sys.argv[1],), as_dict=1)
for r in rows:
    r["lines"] = frappe.db.sql("""select line_type, record_doctype, record_name from "tabCheque Lines" where parent=%s""",
                               (r.name,), as_dict=1) if frappe.db.table_exists("Cheque Lines") else []
print("JSON " + json.dumps(rows, default=str))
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


ARGS = json.dumps({"pe": a.pe, "admin": a.admin, "acc": a.acc})
F = {"after": db_json(a.after, "facts_after", FACTS, ARGS), "before": db_json(a.before, "facts_before", FACTS, ARGS)}
FA = F["after"]
V, PO = FA["vendor"], FA["po"]
SEEN: dict = {}
RUN = time.strftime("%H%M%S")

# ---------------------------------------------------------------- helpers


def base_of(page) -> str:
    return re.match(r"(https?://[^/]+)", page.url).group(1)


def settle(page, ms: int = 1500) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def goto(page, path: str, ms: int = 5000) -> None:
    page.goto(base_of(page) + path)
    settle(page, ms)


def login(side: str, user: str):
    return session(ENVS[side], user, a.password)


def pdf_bytes(text: str) -> bytes:
    body = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    pdf, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(pdf))
        pdf += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return pdf + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)


def cert(name: str) -> dict:
    return {"name": name, "mimeType": "application/pdf", "buffer": pdf_bytes(f"Walk test certificate {name}")}


def photo() -> dict:
    # A 2x2 PNG made at run time (no binary is committed).
    import struct, zlib
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * 2 for _ in range(2))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return {"name": f"walk-cheque-{RUN}.png", "mimeType": "image/png", "buffer": png}


def msme_picker(page):
    return page.locator("label").filter(has_text=re.compile(r"Upload MSME Certificate|Replace Current Attachment")).first


def msme_block(page):
    return page.locator("div").filter(has=page.get_by_text("MSME Details", exact=True)).filter(
        has=page.get_by_text("MSME ID", exact=True)).last


def msme_id_input(page):
    return page.get_by_placeholder(re.compile(r"^e\.g\. UDYAM"))


def wait_read(page) -> None:
    """Wait for the upload and the certificate read (it fails here: no Gemini key) to finish."""
    page.wait_for_timeout(1000)
    for _ in range(60):
        if msme_picker(page).get_attribute("aria-disabled") in (None, "false"):
            break
        page.wait_for_timeout(500)
    settle(page, 1200)


def current_link(page):
    return page.locator('a[target="_blank"]').filter(has=page.locator("svg")).filter(
        has_text=re.compile(r"View Certificate|\.pdf$"))


def frame_shift(page) -> int:
    """How far the app frame slid: the header's distance above the top of the window, or how far an
    overflow-hidden ancestor is scrolled (the bug scrolled the app's overflow-hidden frame). The form's own
    scroll area (overflow auto) scrolling to the input is normal and not counted."""
    return page.evaluate("""() => { let m = 0; for (const e of document.querySelectorAll('html, body, body *')) {
        const s = getComputedStyle(e); if (e.scrollTop > m && (s.overflowY === 'hidden' || s.overflow === 'hidden'))
        m = e.scrollTop; } const h = document.querySelector('header');
        if (h) m = Math.max(m, Math.round(-h.getBoundingClientRect().top)); return m; }""")


def msme_new(side: str) -> None:
    """New Vendor: the hidden picker input focused (as when the file picker is closed without a pick); then an
    upload: CURRENT names the file (after) and Remove takes it off."""
    role, user = "Admin", a.admin
    with login(side, user) as (page, _):
        page.set_viewport_size(VIEW)
        page.locator('[data-sidebar="menu-button"]').get_by_text("Admin Options", exact=True).click()
        page.wait_for_timeout(800)
        page.locator('[data-sidebar="menu-sub-button"]').get_by_text("Vendors", exact=True).click()
        settle(page, 4000)
        w.step(page, "msme", side, role, user, f"{side}: Admin Options › Vendors › New Vendor.",
               click=page.get_by_role("button", name="New Vendor"))
        settle(page, 4000)
        before = frame_shift(page)
        page.locator("label").filter(has_text=re.compile(r"Upload MSME Certificate")) \
            .locator('input[type="file"]').first.evaluate("e => e.focus()")
        page.wait_for_timeout(800)
        shift = frame_shift(page) - before
        SEEN[f"shift_{side}"] = shift
        hdr = page.locator("header").first
        if side == "after":
            w.check("msme", role, "New Vendor: focusing the picker's hidden file input leaves the header and the "
                    "app frame in place (0 px)", f"frame slid {shift} px", shift == 0)
        else:
            w.check("msme", role, "develop: focusing the hidden file input slides the app frame (the bug)",
                    f"frame slid {shift} px", True, kind="info")
        w.step(page, "msme", side, role, user, f"{side}: New Vendor, the MSME picker's hidden file input focused (as "
               f"when the file picker is closed without a pick). App frame slid {shift} px.",
               pins=[pin(msme_picker(page), f"Input focused: app frame slid {shift} px"
                         + (" (header and form off-screen)" if shift else ""),
                         "must" if side == "after" and shift else "info")])
        if side == "before" and SEEN.get("shift_before", 0) == 0:
            w.check("msme", role, "the focus test reproduces the bug on develop (else it proves nothing)",
                    "develop slid 0 px too", False, kind="info")
        page.reload()
        settle(page, 5000)
        scroll_msme(page)
        name = f"msme-cert-N-{RUN}.pdf"
        msme_picker(page).locator('input[type="file"]').set_input_files(cert(name))
        wait_read(page)
        link = current_link(page)
        txt = link.first.inner_text().strip() if link.count() else "no link"
        rm = msme_block(page).get_by_role("button", name="Remove")
        if side == "after":
            w.check("msme", role, f"New Vendor: CURRENT shows the uploaded file's name {name}, with Remove",
                    f"link \"{txt}\"; {rm.count()} Remove", txt == name and rm.count() == 1)
            w.step(page, "msme", side, role, user, f"after: New Vendor, certificate uploaded: CURRENT names it. Remove.",
                   click=rm, pins=[pin(link if link.count() else msme_picker(page), f"CURRENT: \"{txt}\"", "info")])
            settle(page, 800)
            label = msme_picker(page).inner_text().strip()
            w.check("msme", role, "New Vendor: Remove puts the picker back to \"Upload MSME Certificate\"",
                    f"\"{label}\"; CURRENT links {current_link(page).count()}",
                    label == "Upload MSME Certificate" and current_link(page).count() == 0)
            w.step(page, "msme", side, role, user, "after: New Vendor, removed.",
                   pins=[pin(msme_picker(page), f"\"{label}\"", "info")])
        else:
            w.step(page, "msme", side, role, user, f"before: New Vendor, certificate uploaded: CURRENT reads "
                   f"\"{txt}\", {rm.count()} Remove.",
                   pins=[pin(link if link.count() else msme_picker(page), f"CURRENT: \"{txt}\"; no Remove", "info")])


def msme_new_before() -> None:
    msme_new("before")


def msme_new_after() -> None:
    msme_new("after")


def open_edit_vendor(page, side: str, role: str, user: str, why: str) -> None:
    w.step(page, "msme", side, role, user, f"{side}: {V['vendor_name']} ({V['name']}) — {why}",
           click=page.get_by_role("button", name="Edit Vendor Details"))
    settle(page, 1500)


def scroll_msme(page) -> None:
    msme_picker(page).scroll_into_view_if_needed()
    page.wait_for_timeout(400)


# ---------------------------------------------------------------- 1 · MSME


def msme_before() -> None:
    role, user = "Admin", a.admin
    with login("before", user) as (page, _):
        page.set_viewport_size(VIEW)
        goto(page, f"/vendors/{V['name']}")
        open_edit_vendor(page, "before", role, user, "Edit Vendor (develop).")
        scroll_msme(page)
        msme_picker(page).locator('input[type="file"]').set_input_files(cert(f"msme-cert-A-{RUN}.pdf"))
        wait_read(page)
        link = current_link(page)
        txt = link.first.inner_text().strip() if link.count() else "no link"
        removes = msme_block(page).get_by_role("button", name="Remove").count()
        w.check("msme", role, "develop: after an upload the CURRENT link reads \"View Certificate\" and there is no "
                "Remove", f"link: {txt}; Remove buttons: {removes}", True, kind="info")
        uid = f"UDYAM-TN-02-{random.randint(1000000, 9999999)}"
        msme_id_input(page).fill(uid)
        w.step(page, "msme", "before", role, user, f"before: certificate A uploaded (the read fails: no Gemini key), "
               f"MSME ID typed {uid}. CURRENT reads \"{txt}\", no Remove.",
               pins=[pin(link if link.count() else msme_picker(page), f"CURRENT: \"{txt}\"", "info"),
                     pin(msme_id_input(page), f"MSME ID {uid}", "info")])
        msme_picker(page).locator('input[type="file"]').set_input_files(cert(f"msme-cert-B-{RUN}.pdf"))
        wait_read(page)
        val = msme_id_input(page).input_value()
        SEEN["before_replace_id"] = val
        w.check("msme", role, "develop: Replace with an unreadable certificate empties the MSME ID (the bug)",
                f"MSME ID after replace: \"{val}\"", True, kind="info")
        w.step(page, "msme", "before", role, user, "before: certificate B picked as a replacement; the read finds "
               f"no ID. MSME ID now \"{val}\" (develop wipes it before the read).",
               pins=[pin(msme_id_input(page), f"MSME ID: \"{val}\"", "info")])
        page.keyboard.press("Escape")


def msme_after() -> None:
    role, user = "Admin", a.admin
    with login("after", user) as (page, _):
        page.set_viewport_size(VIEW)
        goto(page, f"/vendors/{V['name']}")
        open_edit_vendor(page, "after", role, user, "Edit Vendor. The vendor has no MSME yet.")
        scroll_msme(page)
        name_a = f"msme-cert-A-{RUN}.pdf"
        w.step(page, "msme", "after", role, user, "after: MSME Details before any upload.",
               pins=[pin(msme_picker(page), "\"Upload MSME Certificate\"", "info")])
        msme_picker(page).locator('input[type="file"]').set_input_files(cert(name_a))
        wait_read(page)
        link = current_link(page)
        txt = link.first.inner_text().strip() if link.count() else "no link"
        rm = msme_block(page).get_by_role("button", name="Remove")
        w.check("msme", role, f"after an upload the CURRENT link shows the file's name: {name_a}", txt, txt == name_a)
        w.check("msme", role, "a Remove button after CURRENT", f"{rm.count()} Remove button(s)", rm.count() == 1)
        uid = f"UDYAM-TN-02-{random.randint(1000000, 9999999)}"
        SEEN["uid"] = uid
        msme_id_input(page).fill(uid)
        err = page.get_by_text(re.compile(r"could not be read|Gemini|read", re.I)).filter(
            has_not=page.locator("input")).last
        w.step(page, "msme", "after", role, user, f"after: certificate A uploaded; CURRENT names it, Remove beside it. "
               f"The read fails (no Gemini key on the env), so MSME ID typed by hand: {uid}.",
               pins=[pin(link if link.count() else msme_picker(page), f"CURRENT: \"{txt}\"", "info"),
                     pin(rm, "Remove", "info"), pin(msme_id_input(page), f"MSME ID {uid}", "info")])
        w.step(page, "msme", "after", role, user, "after: Update saves the certificate and the MSME ID.",
               click=page.get_by_role("button", name="Update", exact=True))
        settle(page, 2500)
        got = db_json(a.after, "vendor_after_save", READ_VENDOR, V["name"])
        w.check("msme", role, f"Update saved MSME ID {uid} and a certificate on {V['name']}",
                f"msme_id {got['msme_id']!r}, attachment {'set' if got['msme_attachment'] else 'empty'}",
                got["msme_id"] == uid and bool(got["msme_attachment"]))

        # Reopen: a saved certificate reads "View Certificate"; Replace with an unreadable one keeps the ID.
        goto(page, f"/vendors/{V['name']}")
        open_edit_vendor(page, "after", role, user, "Edit again: the certificate is now saved.")
        scroll_msme(page)
        link = current_link(page)
        txt = link.first.inner_text().strip() if link.count() else "no link"
        w.check("msme", role, "a certificate saved earlier reads \"View Certificate\"", txt, txt == "View Certificate")
        w.step(page, "msme", "after", role, user, f"after: the saved certificate reads \"{txt}\", with Remove.",
               pins=[pin(link if link.count() else msme_picker(page), f"CURRENT: \"{txt}\"", "info"),
                     pin(msme_block(page).get_by_role("button", name="Remove"), "Remove", "info")])
        name_b = f"msme-cert-B-{RUN}.pdf"
        msme_picker(page).locator('input[type="file"]').set_input_files(cert(name_b))
        wait_read(page)
        val = msme_id_input(page).input_value()
        warn = page.get_by_text(re.compile(r"is from the previous certificate"))
        wtxt = warn.first.inner_text().strip() if warn.count() else "no warning"
        amber = warn.first.evaluate("e => getComputedStyle(e).color") if warn.count() else ""
        w.check("msme", role, f"Replace with a certificate the read finds no ID in keeps the MSME ID {uid}",
                f"MSME ID \"{val}\"", val.replace(" ", "") == uid)
        w.check("msme", role, "an amber warning says the ID is the previous certificate's",
                f"{wtxt} (colour {amber})", warn.count() == 1 and uid in wtxt)
        w.step(page, "msme", "after", role, user, f"after: certificate B picked as a replacement; the read finds no "
               f"ID, so the old ID stays with an amber warning.",
               pins=[pin(msme_id_input(page), f"MSME ID kept: \"{val}\"", "info"),
                     pin(warn if warn.count() else msme_id_input(page), wtxt, "info" if warn.count() else "must")])
        scroll_msme(page)
        w.step(page, "msme", "after", role, user, "after: Remove takes the certificate off.",
               click=msme_block(page).get_by_role("button", name="Remove"))
        settle(page, 800)
        label = msme_picker(page).inner_text().strip()
        val = msme_id_input(page).input_value()
        links = current_link(page).count()
        w.check("msme", role, "Remove: picker back to \"Upload MSME Certificate\", MSME ID empty, no CURRENT link",
                f"picker \"{label}\"; MSME ID \"{val}\"; CURRENT links {links}",
                label == "Upload MSME Certificate" and val == "" and links == 0)
        w.step(page, "msme", "after", role, user, "after: removed — no CURRENT, MSME ID cleared, the picker reads "
               "\"Upload MSME Certificate\".",
               pins=[pin(msme_picker(page), f"\"{label}\"", "info"), pin(msme_id_input(page), f"MSME ID \"{val}\"", "info")])
        w.step(page, "msme", "after", role, user, "after: Update with the certificate removed.",
               click=page.get_by_role("button", name="Update", exact=True))
        settle(page, 2500)
        got = db_json(a.after, "vendor_after_remove", READ_VENDOR, V["name"])
        w.check("msme", role, f"Update cleared the vendor's MSME ID and certificate on {V['name']}",
                f"msme_id {got['msme_id']!r}, attachment {got['msme_attachment']!r}",
                not got["msme_id"] and not got["msme_attachment"])
        w.step(page, "msme", "after", role, user, f"after: vendor page after Update; MSME ID reads as empty.",
               pins=[pin(page.get_by_text("MSME ID", exact=True).first, f"DB: msme_id {got['msme_id']!r}, "
                         f"msme_attachment {got['msme_attachment']!r}", "info")])


# ---------------------------------------------------------------- 2 · Security Deposit cheque


def open_deposit(page, side: str, role: str, user: str) -> None:
    goto(page, "/purchase-orders/" + PO["name"].replace("/", "&="), 6000)
    acc = page.get_by_role("button", name=re.compile(r"^Payment Details \/ Refunds"))
    w.step(page, "deposit", side, role, user, f"{side}: {PO['name']} ({PO['vendor_name']}, {PO['status']}) — open "
           "Payment Details / Refunds.", click=acc)
    settle(page, 2000)
    w.step(page, "deposit", side, role, user, f"{side}: Cheques issued for this PO › Add Security Deposit Cheque.",
           click=page.get_by_role("button", name="Add Security Deposit Cheque"))
    settle(page, 1500)


def date_label(dlg):
    return dlg.locator("label").filter(has_text="Cheque/Payment Date").first


def fill_deposit(page, dlg, no: str) -> None:
    dlg.locator('input[type="file"]').first.set_input_files(photo())
    page.wait_for_timeout(1500)
    for _ in range(40):
        if not dlg.get_by_text(re.compile(r"Reading|Uploading", re.I)).count():
            break
        page.wait_for_timeout(500)
    settle(page, 1000)
    dlg.get_by_placeholder("e.g. 004521").fill(no)
    dlg.locator("label").filter(has_text="Amount (₹)").first.locator("xpath=..").locator("input").first.fill("1000")
    dlg.locator('input[type="date"]').first.fill("")


def deposit_before() -> None:
    role, user = "Procurement Executive", a.pe
    with login("before", user) as (page, _):
        page.set_viewport_size(VIEW)
        open_deposit(page, "before", role, user)
        dlg = page.get_by_role("dialog")
        fill_deposit(page, dlg, f"9{RUN}")
        lab = date_label(dlg)
        star = lab.inner_text().strip()
        w.check("deposit", role, "develop: the Cheque/Payment Date label carries the required mark",
                repr(star), True, kind="info")
        w.step(page, "deposit", "before", role, user, "before: photo, cheque number and amount filled; Cheque/Payment "
               "Date left empty. Save.", click=dlg.get_by_role("button", name="Save Security Deposit cheque"),
               pins=[pin(lab, f"Label: \"{star}\"", "info")])
        settle(page, 1500)
        msg = dlg.get_by_text("Enter the Cheque/Payment Date.")
        w.check("deposit", role, "develop: the save is refused with \"Enter the Cheque/Payment Date.\"",
                f"{msg.count()} message(s)", True, kind="info")
        SEEN["before_refused"] = msg.count()
        w.step(page, "deposit", "before", role, user, "before: refused — \"Enter the Cheque/Payment Date.\"",
               pins=[pin(msg if msg.count() else lab, "Refused without a date" if msg.count() else "no message shown",
                         "info")])
        page.keyboard.press("Escape")


def deposit_after() -> None:
    role, user = "Procurement Executive", a.pe
    no = f"9{RUN}"
    with login("after", user) as (page, _):
        page.set_viewport_size(VIEW)
        open_deposit(page, "after", role, user)
        dlg = page.get_by_role("dialog")
        fill_deposit(page, dlg, no)
        lab = date_label(dlg)
        star = lab.inner_text().strip()
        reqmark = lab.locator("span.text-destructive, span.text-red-500, span:text('*')").count()
        w.check("deposit", role, "no required mark on Cheque/Payment Date for a deposit",
                f"label \"{star}\", {reqmark} mark(s)", "*" not in star and reqmark == 0)
        w.step(page, "deposit", "after", role, user, f"after: photo, cheque number {no} and amount ₹1,000 filled; "
               "Cheque/Payment Date left empty. Save.",
               click=dlg.get_by_role("button", name="Save Security Deposit cheque"),
               pins=[pin(lab, f"Label: \"{star}\" — no asterisk", "info")])
        settle(page, 3000)
        rows = db_json(a.after, "cheque_after_add", READ_CHEQUE, no)
        r = rows[0] if rows else {}
        w.check("deposit", role, f"cheque {no} saved as a Security Deposit with no Cheque/Payment Date",
                f"{len(rows)} row(s): type {r.get('cheque_type')}, status {r.get('status')}, date {r.get('cheque_date')!r}",
                len(rows) == 1 and r.get("cheque_type") == "Security Deposit" and not r.get("cheque_date"))
        SEEN["cheque"] = r
        open_dlg = page.get_by_role("dialog").count()
        w.check("deposit", role, "the dialog closed after the save", f"{open_dlg} dialog(s) open", open_dlg == 0)
        row = page.locator("tr").filter(has=page.get_by_role("button", name=no, exact=True))
        cells = row.first.locator("td").all_inner_texts() if row.count() else []
        w.check("deposit", role, "the PO card lists it with \"--\" as its Cheque/Payment Date",
                " | ".join(cells) or "row not found", bool(cells) and cells[5].strip() == "--")
        w.step(page, "deposit", "after", role, user, f"after: saved. The PO card lists cheque {no}; its "
               "Cheque/Payment Date reads \"--\". Open it.", click=page.get_by_role("button", name=no, exact=True),
               pins=[pin(row.first.locator("td").nth(5) if cells else page.get_by_text("Cheques issued").first,
                         f"Cheque/Payment Date: \"{cells[5] if cells else '?'}\"", "info")])
        settle(page, 1500)
        dlg = page.get_by_role("dialog")
        dtxt = dlg.inner_text() if dlg.count() else ""
        m = re.search(r"Cheque/Payment Date\s*\n?\s*(\S+)", dtxt, re.I)
        shown = m.group(1) if m else "?"
        w.check("deposit", role, "the cheque's detail shows \"--\" for its Cheque/Payment Date", shown, shown == "--",
                kind="should")
        w.step(page, "deposit", "after", role, user, f"after: cheque {no} opened from the PO card: Cheque/Payment "
               f"Date \"{shown}\".", pins=[pin(dlg.get_by_text(re.compile(r"^Cheque/Payment Date$", re.I)).first,
                                             f"Shows \"{shown}\"", "info" if shown == "--" else "should"),
                                         pin(dlg.locator("img").first, "Photo does not render: likely the walk's "
                                             "2x2 test PNG, not this change", "info", "guess")])
        page.keyboard.press("Escape")
        settle(page, 500)

        # The Cheque Tracker shows the same "--", and its row's Edit opens with the date empty.
        sidebar(page, "Cheque Tracker")
        settle(page, 3000)
        tab = page.get_by_role("button", name=re.compile(r"^Security Deposits"))
        if tab.count():
            w.step(page, "deposit", "after", role, user, "after: Cheque Tracker › Security Deposits.", click=tab)
            settle(page, 2500)
        cell = page.locator("tr").filter(has_text=no)
        txt = cell.first.inner_text() if cell.count() else ""
        w.check("deposit", role, f"the Cheque Tracker lists {no} with \"--\" for its date",
                txt.replace("\n", " | ")[:200] or "row not found", bool(txt) and "--" in txt, kind="should")
        edit = page.get_by_role("button", name=f"Edit cheque {no}", exact=True)
        w.step(page, "deposit", "after", role, user, f"after: Cheque Tracker — cheque {no}. Edit.", click=edit,
               pins=[pin(cell if cell.count() else page.locator("table").first,
                         txt.replace("\n", " | ")[:160] or "not listed", "info" if txt else "should")])
        settle(page, 2000)
        dlg = page.get_by_role("dialog").last
        lab = date_label(dlg)
        val = dlg.locator('input[type="date"]').first.input_value()
        star = lab.inner_text().strip()
        w.check("deposit", role, "Edit opens with Cheque/Payment Date empty and not marked required",
                f"value {val!r}, label \"{star}\"", val == "" and "*" not in star)
        note = dlg.locator("textarea")
        if note.count():
            note.first.fill(f"Walk {RUN}: edited with no date")
        w.step(page, "deposit", "after", role, user, "after: Edit — the date box is empty and not required"
               + ("; a note typed" if note.count() else "") + ". Save changes.",
               click=dlg.get_by_role("button", name="Save changes"),
               pins=[pin(lab, f"\"{star}\", value \"{val}\"", "info")])
        settle(page, 2500)
        err = page.get_by_role("dialog").get_by_text(re.compile(r"Enter the Cheque/Payment Date"))
        open_n = page.get_by_role("dialog").count()
        rows = db_json(a.after, "cheque_after_edit", READ_CHEQUE, no)
        r = rows[0] if rows else {}
        w.check("deposit", role, "Save changes went through (dialog closed) and it stays with no date",
                f"{open_n} dialog(s) open, {err.count()} date error(s); date {r.get('cheque_date')!r}, status "
                f"{r.get('status')}", open_n == 0 and bool(rows) and not r.get("cheque_date"))


def deposit_rule() -> None:
    for side in ("before", "after"):
        f = F[side]
        if side == "after":
            w.check("deposit", "server", "after: header_problem lets a Security Deposit with no date through",
                    repr(f["rule_deposit"]), f["rule_deposit"] is None)
            w.check("deposit", "server", "after: header_problem still refuses a Payment cheque with no date",
                    repr(f["rule_payment"]), f["rule_payment"] == "Enter the Cheque/Payment Date.")
            cf = f["cheque_date_field"]
            w.check("deposit", "server", "after: Cheques.cheque_date not reqd, mandatory for non-deposits",
                    json.dumps(cf), not cf["reqd"] and "Security Deposit" in (cf["mandatory_depends_on"] or ""))
        else:
            w.check("deposit", "server", "before: header_problem refuses a deposit with no date (the bug)",
                    repr(f["rule_deposit"]), True, kind="info")
    n = FA["payment_cheques_editable_header"]
    w.check("deposit", "data", "a Payment cheque in Approval Pending, to see its Edit still mark the date required",
            f"{n} in this data (Edit of an Issued/Cleared one is photo only); covered by the server rule above",
            n > 0, kind="info")


# ---------------------------------------------------------------- 3 · Project Invoices export


def read_csv(path: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(Path(path).read_text(encoding="utf-8-sig"))))


def csv_step(page, side: str, role: str, user: str, title: str, rows: list[list[str]], pins_text: list[tuple]) -> None:
    """Show a downloaded CSV as a screen: a plain table of its rows."""
    head = "".join(f"<th>{html.escape(c)}</th>" for c in rows[0]) if rows else ""
    body = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in rows[1:15])
    more = f"<p>… {len(rows) - 15} more rows</p>" if len(rows) > 15 else ""
    page.set_content(f"""<html><body style="font:13px system-ui;margin:16px"><h3 id=t>{html.escape(title)}</h3>
        <table id=c border=1 cellpadding=4 style="border-collapse:collapse"><thead id=h><tr>{head}</tr></thead>
        <tbody>{body}</tbody></table>{more}</body></html>""")
    pins = [pin(page.locator(sel), text, kind) for sel, text, kind in pins_text]
    w.step(page, "export", side, role, user, title, pins=pins, settle_ms=300)


def open_tab(page, project: str, side: str, role: str, user: str, pname: str) -> None:
    goto(page, f"/projects/{project}", 7000)
    w.step(page, "export", side, role, user, f"{side}: {pname} ({project}) — Financials.",
           click=page.locator("main").get_by_role("button", name="Financials", exact=True))
    settle(page, 2500)
    w.step(page, "export", side, role, user, f"{side}: Financials › Project Invoices.",
           click=page.locator("main").get_by_role("button", name="Project Invoices", exact=True))
    settle(page, 3000)


def tab_export_button(page):
    """The tab's Export: the card header's button with the download icon (other Financials tabs are unmounted)."""
    return page.get_by_role("button", name="Export", exact=True).filter(has=page.locator("svg.lucide-download"))


def sheet_export(page, side: str, role: str, user: str) -> list[list[str]]:
    goto(page, "/", 4000)  # a CSV step replaced the page with its table: back into the app first
    sidebar(page, "Project Invoices")
    settle(page, 5000)
    btn = page.get_by_role("button", name="Export", exact=True)
    with page.expect_download(timeout=90000) as d:
        w.step(page, "export", side, role, user, f"{side}: sidebar › Project Invoices sheet › Export.", click=btn)
    p = d.value.path()
    (out / "csv").mkdir(exist_ok=True)
    keep = out / "csv" / f"sheet_{side}_{role.replace(' ', '_')}.csv"
    keep.write_bytes(Path(p).read_bytes())
    return read_csv(str(keep))


def export_before() -> None:
    role, user = "Admin", a.admin
    big = F["before"]["big"]
    pname = big["invoices"][0]["project_name"]
    with login("before", user) as (page, _):
        page.set_viewport_size(VIEW)
        open_tab(page, big["project"], "before", role, user, pname)
        add = page.get_by_role("button", name=re.compile(r"Add Invoice"))
        n = tab_export_button(page).count()
        w.check("export", role, "develop: no Export on the Project Invoices tab", f"{n} Export button(s) next to "
                "Add Invoice", True, kind="info")
        w.step(page, "export", "before", role, user, f"before: the Project Invoices tab — Add Invoice only "
               f"({n} Export).", pins=[pin(add, f"Add Invoice; {n} Export beside it", "info")])
        rows = sheet_export(page, "before", role, user)
        SEEN["sheet_before_head"] = rows[0]
        w.check("export", role, "develop: the sheet's CSV for Admin has an extra \"actions\" column (the bug)",
                f"{len(rows[0])} columns: {', '.join(rows[0])}", True, kind="info")
        csv_step(page, "before", role, user, f"before: the sheet's CSV — {len(rows[0])} columns, "
                 f"{len(rows) - 1} rows.", rows, [("#h", f"{len(rows[0])} columns: " + ", ".join(rows[0]), "info")])


def expected_rows(inv: list[dict]) -> dict[str, dict]:
    return {r["invoice_no"]: r for r in inv}


def compare_tab_csv(role: str, label: str, rows: list[list[str]], inv: list[dict]) -> None:
    head, body = rows[0], rows[1:]
    w.check("export", role, f"{label}: the 9 columns, in the sheet's order", ", ".join(head), head == COLS)
    w.check("export", role, f"{label}: one row per invoice of the project ({len(inv)})", f"{len(body)} rows",
            len(body) == len(inv))
    exp = expected_rows(inv)
    bad = []
    for r in body:
        d = dict(zip(head, r))
        e = exp.get(d.get("Invoice No"))
        if not e:
            bad.append(f"{d.get('Invoice No')}: not an invoice of the project")
            continue
        probs = []
        if d["Project"] != e["project_name"]:
            probs.append(f"Project {d['Project']!r} != {e['project_name']!r}")
        if d["Customer"] != (e["company_name"] or "--"):
            probs.append(f"Customer {d['Customer']!r} != {e['company_name']!r}")
        for col, key in (("Invoice (Excl. GST)", "amount_excl_gst"), ("Invoice (Incl. GST)", "amount")):
            try:
                if abs(float(d[col] or 0) - float(e[key] or 0)) > 0.005:
                    probs.append(f"{col} {d[col]} != {e[key]}")
            except ValueError:
                probs.append(f"{col} {d[col]!r} not a number")
        who = e["owner_name"] or e["owner"]
        if d["Created By"] != who:
            probs.append(f"Created By {d['Created By']!r} != {who!r}")
        if bool(e["inflows"]) != (d["Inflows"] not in ("--", "")):
            probs.append(f"Inflows {d['Inflows']!r} vs {len(e['inflows'])} inflow(s)")
        if probs:
            bad.append(f"{e['invoice_no']}: " + "; ".join(probs))
    w.check("export", role, f"{label}: every row matches the DB (project, customer, both amounts, inflows, "
            "Created By)", f"{len(bad)} differ" + (": " + " | ".join(bad[:3]) if bad else ""), not bad)


def tab_export(page, side: str, role: str, user: str, project: str, pname: str) -> list[list[str]]:
    btn = tab_export_button(page)
    for _ in range(30):
        if btn.count() and btn.first.is_enabled():
            break
        page.wait_for_timeout(500)
    with page.expect_download(timeout=60000) as d:
        w.step(page, "export", side, role, user, f"{side}: the Project Invoices tab — Export, next to Add Invoice.",
               click=btn)
    fn = d.value.suggested_filename
    (out / "csv").mkdir(exist_ok=True)
    keep = out / "csv" / f"tab_{project}_{role.replace(' ', '_')}.csv"
    keep.write_bytes(Path(d.value.path()).read_bytes())
    want = re.sub(r'[/\\?%*:|"<>]', "-", f"{pname}_Project_Invoices")
    w.check("export", role, f"the file is named {want}_<timestamp>.csv", fn,
            fn.startswith(want + "_") and fn.endswith(".csv"))
    return read_csv(str(keep))


def export_after_admin() -> None:
    role, user = "Admin", a.admin
    big = FA["big"]
    pname = big["invoices"][0]["project_name"]
    with login("after", user) as (page, _):
        page.set_viewport_size(VIEW)
        open_tab(page, big["project"], "after", role, user, pname)
        rows = tab_export(page, "after", role, user, big["project"], pname)
        compare_tab_csv(role, f"{pname} tab CSV", rows, big["invoices"])
        SEEN["tab_big"] = rows
        csv_step(page, "after", role, user, f"after: the tab's CSV for {pname} — {len(rows) - 1} rows, "
                 f"{len(rows[0])} columns.", rows,
                 [("#h", ", ".join(rows[0]), "info")] + (
                     [("#c tbody tr:first-child td:last-child",
                       "Created By prints the email for a user with no Nirmaan Users record (known, both exports)",
                       "nit")] if any("@" in r[-1] for r in rows[1:2]) else []))
        sheet = sheet_export(page, "after", role, user)
        SEEN["sheet_after"] = sheet
        w.check("export", role, "the sheet's CSV for Admin has the 9 columns, no \"actions\"",
                f"{len(sheet[0])}: {', '.join(sheet[0])}", sheet[0] == COLS)
        same = [r for r in rows[1:] if r in sheet[1:]]
        w.check("export", role, f"every tab row is in the sheet's CSV byte for byte ({len(rows) - 1})",
                f"{len(same)} of {len(rows) - 1}" + ("" if sheet_has_all() else
                                                       f"; the sheet's CSV holds {len(sheet) - 1} of {FA['total_invoices']} invoices"),
                len(same) == len(rows) - 1)
        csv_step(page, "after", role, user, f"after: the sheet's CSV — {len(sheet[0])} columns, {len(sheet) - 1} rows.",
                 sheet, [("#h", f"{len(sheet[0])} columns: " + ", ".join(sheet[0]), "info")])


def sheet_has_all() -> bool:
    s = SEEN.get("sheet_after")
    return bool(s) and len(s) - 1 == FA["total_invoices"]


def export_after_acc() -> None:
    role, user = "Accountant", a.acc
    inf = FA["inflow"]
    if not inf:
        w.check("export", role, "a project whose invoice has an inflow", "none in this data", False, kind="info")
        return
    pname = inf["invoices"][0]["project_name"]
    with login("after", user) as (page, _):
        page.set_viewport_size(VIEW)
        open_tab(page, inf["project"], "after", role, user, pname)
        rows = tab_export(page, "after", role, user, inf["project"], pname)
        compare_tab_csv(role, f"{pname} tab CSV (Accountant)", rows, inf["invoices"])
        withinf = [r for r in rows[1:] if r[6] not in ("--", "")]
        csv_step(page, "after", role, user, f"after (Accountant): the tab's CSV for {pname}.", rows,
                 [("#h", ", ".join(rows[0]), "info")] + ([("#c tbody tr:first-child td:nth-child(7)",
                                                         f"Inflows: {withinf[0][6]}", "info")] if withinf else []))
        sheet = sheet_export(page, "after", role, user)
        w.check("export", role, "the sheet's CSV for the Accountant has the 9 columns, no \"actions\"",
                f"{len(sheet[0])}: {', '.join(sheet[0])}", sheet[0] == COLS)
        drop = lambda r: r[:6] + r[7:]
        same = [r for r in rows[1:] if drop(r) in [drop(x) for x in sheet[1:]]]
        w.check("export", role, "the tab's rows match the sheet's CSV in every column but Inflows",
                f"{len(same)} of {len(rows) - 1}", len(same) == len(rows) - 1)
        diffs = []
        for r in rows[1:]:
            twin = next((x for x in sheet[1:] if x[0] == r[0]), None)
            if twin and twin[6] != r[6]:
                diffs.append((r[0], r[6], twin[6], sheet.index(twin)))
        w.check("export", role, "Inflows: the tab and the sheet write the same (the commit: \"cannot drift apart\")",
                "; ".join(f"{n}: tab \"{t}\", sheet \"{sh}\" (sheet row {i}, past its first page of 50)"
                          for n, t, sh, i in diffs) or "same", not diffs, kind="should")
        shown = [sheet[0]] + [x for x in sheet[1:] if x[0] in {d[0] for d in diffs}] if diffs else sheet
        csv_step(page, "after", role, user, f"after (Accountant): the sheet's CSV — {len(sheet[0])} columns"
                 + (f"; its row for {diffs[0][0]}" if diffs else "") + ".", shown,
                 [("#h", f"{len(sheet[0])} columns: " + ", ".join(sheet[0]), "info")] + (
                     [("#c tbody tr:first-child td:nth-child(7)",
                       f"Sheet writes \"{diffs[0][2]}\" where the tab writes \"{diffs[0][1]}\": the sheet loads "
                       "inflows only for the invoices on its visible page (AllProjectInvoices.tsx:321) but exports "
                       "every row. Pre-existing in the sheet; the new tab export is the correct one.", "should")]
                     if diffs else []))


# ---------------------------------------------------------------- run


def guarded(cid: str, fn, tries: int = 2) -> None:
    for attempt in range(1, tries + 1):
        steps, checks = len(w.data["steps"]), len(w.data["checks"])
        try:
            fn()
            return
        except Exception as e:
            traceback.print_exc()
            del w.data["steps"][steps:], w.data["checks"][checks:]
            if attempt == tries:
                w.status(cid, "failed", f"walk stopped in {fn.__name__}: {type(e).__name__}: "
                         f"{str(e).splitlines()[0][:160]}")


w.check("msme", "data", "the walk's records are the same on both envs",
        f"vendor {V['name']} / {F['before']['vendor']['name']}; PO {PO['name']} / {F['before']['po']['name']}",
        V["name"] == F["before"]["vendor"]["name"] and PO["name"] == F["before"]["po"]["name"], kind="info")
w.check("deposit", a.pe, f"the Procurement Executive can see {PO['name']}", str(FA["pe_sees_po"]), FA["pe_sees_po"] == 1)
w.check("export", "data", f"Admin and Accountant see the {len(FA['big']['invoices'])} invoices of {FA['big']['project']}",
        f"Admin {FA['sees_admin']}, Accountant {FA['sees_acc']}",
        FA["sees_admin"] == FA["sees_acc"] == len(FA["big"]["invoices"]), kind="info")

PLAN = [("msme", msme_new_before), ("msme", msme_before), ("deposit", deposit_before), ("export", export_before),
        ("msme", msme_new_after), ("msme", msme_after), ("deposit", deposit_after), ("deposit", deposit_rule),
        ("export", export_after_admin), ("export", export_after_acc)]


def side_of(fn) -> str:
    return "before" if fn.__name__.endswith("_before") else "after"


SERVED = {"side": None}


def serve_only(side: str) -> None:
    if SERVED["side"] == side:
        return
    other = "after" if side == "before" else "before"
    subprocess.run([DEVENV, "stop", ENVS[other]], capture_output=True, text=True, timeout=300)
    res = subprocess.run([DEVENV, "serve", ENVS[side], "--wait"], capture_output=True, text=True, timeout=900)
    if res.returncode != 0 and "already serving" not in res.stdout + res.stderr:
        sys.exit(f"walk: could not serve {ENVS[side]}:\n{res.stdout[-800:]}\n{res.stderr[-800:]}")
    SERVED["side"] = side


if a.one_lane:
    PLAN = [x for x in PLAN if side_of(x[1]) == "before"] + [x for x in PLAN if side_of(x[1]) == "after"]
for cid, fn in PLAN:
    if not a.only or fn.__name__ in a.only:
        if a.one_lane and fn is not deposit_rule:
            serve_only(side_of(fn))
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
print(w.save())
