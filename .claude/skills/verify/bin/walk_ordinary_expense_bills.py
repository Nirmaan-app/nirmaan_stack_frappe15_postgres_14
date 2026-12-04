#!/usr/bin/env python3
"""Walk an ordinary expense's invoice becoming an Expense bill (#1818, spec #1812), as an Accountant.

    devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
    devenv.sh run <task> set-password walk-accountant@example.com <pw>
    python3 .claude/skills/verify/bin/walk_ordinary_expense_bills.py --task <task> --password <pw> [--accountant <email>]

Seeds a made-up Approved Project Expense of ₹1,180 paid by bank, with no invoice (`ordinary_expense_bills_seed.py`).
An Accountant both edits Project Expenses until they are paid and approves Expense bills.

1. Dashboard -> Project Expenses -> Approved: the seeded expense's row; Edit (pencil) opens "Edit Project Expense".
2. Invoice Ref typed, a made-up PDF uploaded, Save Changes: the dialog closes. DB: the Expense holds the file and the
   ref, and has one Expense bill: latest, Pending, no statement line, compared with the Expense's own ₹1,180,
   uploaded by the Accountant.
3. Sidebar Vendor Invoice Recon -> All Invoices -> Other expenses, searched by who paid: the bill's row.
   Its Spend date reads "--": the Expense is not paid yet.
4. A one-shot worker on the env's `long` queue reads the bill (the env serves no worker; its reader key is refused,
   so it ends Not read). Pending Invoice Approvals -> Other expenses, searched the same way: the bill's row, with
   Approve.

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
PE = "Project Expenses"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--accountant", default="walk-accountant@example.com")
a = ap.parse_args()

STAMP = datetime.datetime.now(datetime.timezone.utc).strftime("%m%d%H%M%S")
TODAY = datetime.date.today()


def expect(ok: bool, what: str) -> None:
    if not ok:
        raise AssertionError(f"MISS: {what}")
    print(f"ok   {what}")


def script(name: str, *args: str) -> str:
    res = subprocess.run([DEVENV, "script", a.task, str(BIN / name), *args], capture_output=True, text=True)
    if res.returncode:
        raise RuntimeError(f"{name} failed:\n{res.stdout[-2000:]}\n{res.stderr[-2000:]}")
    return res.stdout


def marked(stdout: str, marker: str) -> dict:
    return json.loads(next(l for l in stdout.splitlines() if l.startswith(marker + " ")).removeprefix(marker + " "))


def db(out: Path, name: str, expense: str) -> dict:
    """The Expense's invoice fields and its Expense bills, saved beside the screenshots as `<name>.db.json`."""
    got = marked(script("expense_bills_db.py", PE, expense), "EXPENSE_BILLS_DB")[expense]
    (out / f"{name}.db.json").write_text(json.dumps(got, indent=2, default=str))
    return got


def bill_pdf(path: Path, number: str) -> Path:
    """A one-page made-up tax invoice for ₹1,180 (base ₹1,000, GST ₹180)."""
    lines = [(16, "Test Kumbh Stationers"), (11, "TAX INVOICE"), (11, f"Invoice No: {number}"),
             (11, f"Invoice Date: {TODAY.strftime('%d-%m-%Y')}"), (11, "Item: Office supplies"),
             (11, "Taxable value: Rs 1000.00"), (11, "GST 18%: Rs 180.00"), (13, "Grand Total (incl. GST): Rs 1,180.00")]
    text = "BT\n" + "".join(f"/F1 {s} Tf 1 0 0 1 60 {760 - 30 * i} Tm ({t}) Tj\n" for i, (s, t) in enumerate(lines)) + "ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    # The second line's high bytes mark the file binary, as every real PDF's does (see walk_expense_bills.py).
    body, offsets = "%PDF-1.4\n%\xe2\xe3\xcf\xd3\n", []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{i} 0 obj\n{obj}\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(body.encode("latin-1"))
    return path


def find_row(page, search: str):
    page.get_by_placeholder(re.compile("search", re.I)).first.fill(search)
    row = page.get_by_role("row").filter(has_text=search)
    row.first.wait_for(timeout=30_000)
    page.wait_for_load_state("networkidle")
    return row


seeded = marked(script("ordinary_expense_bills_seed.py", STAMP), "ORDINARY_EXPENSE_BILLS_SEED")
print(f"seeded: {seeded}")
expense, payer, description = seeded["name"], seeded["payer"], seeded["description"]
ref = f"WOE-{STAMP}"

with session(a.task, a.accountant, a.password) as (page, out):
    # 1. Dashboard -> Project Expenses -> Approved -> the row's Edit.
    sidebar(page, "Dashboard")
    page.get_by_text("Project Expenses", exact=True).first.click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name=re.compile(r"^Approved \d+$")).click()
    page.wait_for_load_state("networkidle")
    row = find_row(page, description)
    expect(row.count() == 1, "Project Expenses -> Approved: one row for the seeded expense")
    save(page, out, "01-project-expenses-approved")
    row.first.locator("button:has(svg.lucide-pencil)").click()
    page.get_by_text("Edit Project Expense", exact=True).wait_for()

    # 2. Invoice Ref, a file, Save Changes.
    page.locator("#invoice_ref_edit").fill(ref)
    page.locator('input[type="file"]').last.set_input_files(str(bill_pdf(out / f"walkoe-{STAMP}.pdf", ref)))
    page.wait_for_timeout(500)
    save(page, out, "02-edit-dialog-invoice-chosen")
    page.get_by_role("button", name="Save Changes").click()
    page.get_by_text("Edit Project Expense", exact=True).wait_for(state="hidden", timeout=60_000)
    save(page, out, "03-saved")
    got = db(out, "03-saved", expense)
    expect(bool(got["expense"]["invoice_attachment"]) and got["expense"]["invoice_ref"] == ref,
           f"DB: the Expense holds the file and the ref: {got['expense']}")
    expect(len(got["bills"]) == 1, f"DB: one Expense bill on the Expense: {len(got['bills'])}")
    bill = got["bills"][0]
    expect((bill["is_latest"], bill["status"], bill["statement_line"], float(bill["line_amount"]),
            bill["uploaded_by"], bill["bill_file"], bill["invoice_no"]) ==
           (1, "Pending", None, 1180.0, a.accountant, got["expense"]["invoice_attachment"], ref),
           f"DB: latest, Pending, no statement line, compared with the Expense's ₹1,180, by the Accountant: {bill}")

    # 3. All Invoices -> Other expenses: the bill's row.
    sidebar(page, "Vendor Invoice Recon")
    page.get_by_role("button", name="All Invoices").click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name=re.compile(r"^Other expenses")).click()
    page.wait_for_load_state("networkidle")
    row = find_row(page, payer)
    text = row.first.inner_text()
    expect(row.count() == 1 and expense in text, f"All Invoices -> Other expenses: the bill's row: {text!r}")
    expect(text.lstrip().startswith("--") and "1970" not in text, "All Invoices: an unpaid Expense's Spend date is --")
    save(page, out, "04-all-invoices-other-expenses")

    # 4. A one-shot worker reads the bill; then Pending Invoice Approvals -> Other expenses.
    worker = subprocess.run([DEVENV, "run", a.task, "worker", "--queue", "long", "--burst"],
                            capture_output=True, text=True)
    (out / "05-worker.txt").write_text(worker.stdout + worker.stderr)
    got = db(out, "05-checked", expense)["bills"][0]
    expect(got["bill_check"] != "Checking",
           f"DB: the worker checked the bill: {got['bill_check']} ({got['bill_check_reason']})")
    page.get_by_role("button", name="Pending Invoice Approvals").click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name=re.compile(r"^Other expenses")).click()
    page.wait_for_load_state("networkidle")
    row = find_row(page, payer)
    text = row.first.inner_text()
    expect(row.count() == 1 and "Approve" in text and "1970" not in text,
           f"Pending Invoice Approvals -> Other expenses: the bill's row with Approve: {text!r}")
    save(page, out, "05-pending-approvals-other-expenses")
    print(f"evidence: {out}")
