#!/usr/bin/env python3
"""Walk two picked invoice files joined into one PDF and saved as ONE Expense bill, Not checked (owner, 2026-12-05).

    devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
    devenv.sh run <task> set-password walk-accountant@example.com <pw>
    devenv.sh run <task> set-password walk-accountant-lead@example.com <pw>   # after the seed below has made them
    python3 .claude/skills/verify/bin/walk_joined_invoice_bills.py --task <task> --password <pw>

Seeds three made-up ordinary expenses of ₹1,180 (`joined_invoice_bills_seed.py`). In each dialog two made-up
one-page PDFs are picked. The dialog joins them into one PDF and saves it with the file count, so its Expense bill
is Not checked at once, compared with the expense's ₹1,180, and never read.

1. Accountant: Dashboard -> Project Expenses -> Approved -> the seeded row's Edit -> Invoice Ref, two files ->
   Save Changes. DB: the Expense holds one 2-page PDF `<expense>-invoice.pdf`, and one Expense bill on it, Not
   checked, Pending, against ₹1,180.
2. Accountant: Dashboard -> Non-Project Expenses -> the seeded row's Edit -> Invoice Details, date, ref, two files ->
   Save Changes. DB as in 1.
3. Accountant Lead: Project Payment & Expense -> Payment Done / Reconciliation Done -> the paid row's Upload Inv ->
   two files, ref, date. The bill's figures are asked for. Save Invoice with them blank is refused on screen
   ("Enter the bill's total.") and nothing is saved. With total ₹1,180, base ₹1,000, GST ₹180: the dialog closes.
   DB: one 2-page PDF on the Expense, its Expense bill Not checked, Approved by the Lead, with those figures.
4. A one-shot worker on the env's `long` queue runs: every bill above stays Not checked, never claimed by a reader.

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
PE, NPE = "Project Expenses", "Non Project Expenses"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--accountant", default="walk-accountant@example.com")
ap.add_argument("--lead", default="walk-accountant-lead@example.com")
a = ap.parse_args()

STAMP = datetime.datetime.now(datetime.timezone.utc).strftime("%m%d%H%M%S")
TODAY = datetime.date.today().isoformat()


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


def db(out: Path, name: str, doctype: str, expense: str) -> dict:
    """The Expense's invoice, its file's pages and its Expense bills, saved beside the screenshots."""
    got = marked(script("joined_invoice_bills_db.py", doctype, expense), "JOINED_INVOICE_BILLS_DB")
    (out / f"{name}.db.json").write_text(json.dumps(got, indent=2, default=str))
    return got


def pdf(path: Path, text: str) -> Path:
    """A readable one-page made-up PDF with one line of text."""
    stream = f"BT /F1 14 Tf 1 0 0 1 60 760 Tm ({text}) Tj ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    body, offsets = "%PDF-1.4\n%\xe2\xe3\xcf\xd3\n", []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{i} 0 obj\n{obj}\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    path.write_bytes(body.encode("latin-1"))
    return path


def two_files(out: Path, key: str) -> list[str]:
    return [str(pdf(out / f"walkji-{key}-{i}.pdf", f"WalkJI {STAMP} {key} page {i}")) for i in (1, 2)]


def pick(page, files: list[str]) -> None:
    page.locator('input[type="file"]').last.set_input_files(files)
    page.get_by_role("list", name="Invoice files").get_by_role("listitem").nth(len(files) - 1).wait_for()


def find_row(page, search: str):
    page.get_by_placeholder(re.compile("search", re.I)).first.fill(search)
    row = page.get_by_role("row").filter(has_text=search)
    row.first.wait_for(timeout=30_000)
    page.wait_for_load_state("networkidle")
    return row


def joined_bill(got: dict, expense: str, status: str) -> dict:
    """Asserts one 2-page joined PDF on the Expense and one latest Expense bill on it, Not checked, against ₹1,180."""
    file = got["file"] or {}
    expect(file.get("pages") == 2 and file.get("file_name") == f"{expense}-invoice.pdf",
           f"DB: {expense} holds one joined 2-page PDF: {file}")
    expect(len(got["bills"]) == 1, f"DB: {expense} has one Expense bill: {len(got['bills'])}")
    bill = got["bills"][0]
    expect((bill["bill_check"], bill["status"], bill["is_latest"], float(bill["line_amount"]), bill["bill_file"]) ==
           ("Not checked", status, 1, 1180.0, got["expense"]["invoice_attachment"]),
           f"DB: {expense}'s bill is Not checked, {status}, against ₹1,180, on the joined PDF: {bill}")
    return bill


seeded = marked(script("joined_invoice_bills_seed.py", STAMP), "JOINED_INVOICE_BILLS_SEED")
print(f"seeded: {seeded}")

with session(a.task, a.accountant, a.password) as (page, out):
    # 1. Edit Project Expense.
    expense = seeded["project"]
    sidebar(page, "Dashboard")
    page.get_by_text("Project Expenses", exact=True).first.click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name=re.compile(r"^Approved \d+$")).click()
    page.wait_for_load_state("networkidle")
    row = find_row(page, f"WalkJI {STAMP} project")
    expect(row.count() == 1, "Project Expenses -> Approved: one row for the seeded expense")
    row.first.locator("button:has(svg.lucide-pencil)").click()
    page.get_by_text("Edit Project Expense", exact=True).wait_for()
    page.locator("#invoice_ref_edit").fill(f"WJP-{STAMP}")
    pick(page, two_files(out, "project"))
    save(page, out, "01a-edit-project-expense-two-files")
    page.get_by_role("button", name="Save Changes").click()
    page.get_by_text("Edit Project Expense", exact=True).wait_for(state="hidden", timeout=90_000)
    save(page, out, "01b-saved")
    joined_bill(db(out, "01b-saved", PE, expense), expense, "Pending")

    # 2. Edit Non-Project Expense.
    expense = seeded["non_project"]
    sidebar(page, "Dashboard")
    page.get_by_text("Non-Project Expenses", exact=True).first.click()
    page.wait_for_load_state("networkidle")
    row = find_row(page, f"WalkJI {STAMP} non-project")
    expect(row.count() == 1, "Non-Project Expenses: one row for the seeded expense")
    row.first.locator("button:has(svg.lucide-pencil)").click()
    page.get_by_text("Edit Non-Project Expense", exact=True).wait_for()
    checkbox = page.locator("#recordInvoiceDetails_edit_npe")
    if checkbox.get_attribute("data-state") != "checked":
        checkbox.click()
    page.locator("#invoice_date_edit_npe").fill(TODAY)
    page.locator("#invoice_ref_edit_npe").fill(f"WJN-{STAMP}")
    pick(page, two_files(out, "non-project"))
    save(page, out, "02a-edit-non-project-expense-two-files")
    page.get_by_role("button", name="Save Changes").click()
    page.get_by_text("Edit Non-Project Expense", exact=True).wait_for(state="hidden", timeout=90_000)
    save(page, out, "02b-saved")
    joined_bill(db(out, "02b-saved", NPE, expense), expense, "Pending")

with session(a.task, a.lead, a.password) as (page, out):
    # 3. Payment Done -> Upload Inv, as the Accountant Lead: approved at once, so the figures are asked for.
    expense = seeded["paid"]
    sidebar(page, "Project Payment & Expense")
    page.get_by_role("button", name=re.compile(r"^Payment Done \/ Reconciliation Done")).click()
    page.wait_for_load_state("networkidle")
    row = find_row(page, f"WalkJI {STAMP} paid")
    row.get_by_role("button", name="Upload Inv").click()
    dialog = page.get_by_role("alertdialog")
    dialog.get_by_role("button", name="Save Invoice").wait_for()
    pick(page, two_files(out, "paid"))
    page.locator("#invoice_ref_update_id").fill(f"WJD-{STAMP}")
    page.locator("#invoice_date_update_id").fill(TODAY)
    page.locator("#bill_figure_invoice_amount").wait_for()
    save(page, out, "03a-payment-done-two-files-figures-asked")
    dialog.get_by_role("button", name="Save Invoice").click()
    page.get_by_text("Enter the bill's total.").first.wait_for()
    expect(dialog.is_visible(), "Payment Done: Save Invoice with no figures is refused and the dialog stays")
    save(page, out, "03b-figures-required")
    got = db(out, "03b-figures-required", NPE, expense)
    expect(not got["bills"] and not got["expense"]["invoice_attachment"], f"DB: nothing saved yet: {got}")
    page.locator("#bill_figure_invoice_amount").fill("1180")
    page.locator("#bill_figure_invoice_base_amount").fill("1000")
    page.locator("#bill_figure_invoice_gst_amount").fill("180")
    save(page, out, "03c-figures-given")
    dialog.get_by_role("button", name="Save Invoice").click()
    dialog.wait_for(state="hidden", timeout=90_000)
    page.wait_for_load_state("networkidle")
    save(page, out, "03d-saved")
    bill = joined_bill(db(out, "03d-saved", NPE, expense), expense, "Approved")
    expect((bill["approved_by"], float(bill["invoice_amount"]), float(bill["invoice_base_amount"]),
            float(bill["invoice_gst_amount"])) == (a.lead, 1180.0, 1000.0, 180.0),
           f"DB: approved by the Lead with the figures they gave: {bill}")

    # 4. A one-shot worker: nothing reads these bills.
    worker = subprocess.run([DEVENV, "run", a.task, "worker", "--queue", "long", "--burst"],
                            capture_output=True, text=True)
    (out / "04-worker.txt").write_text(worker.stdout + worker.stderr)
    for doctype, key in ((PE, "project"), (NPE, "non_project"), (NPE, "paid")):
        bill = db(out, f"04-after-worker-{key}", doctype, seeded[key])["bills"][0]
        expect((bill["bill_check"], bill["read_claimed_at"]) == ("Not checked", None),
               f"DB: after the worker, {seeded[key]}'s bill is still Not checked and was never claimed: {bill}")
    print(f"evidence: {out}")
