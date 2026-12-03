#!/usr/bin/env python3
"""Walk an Expense bill's supplier, GSTIN, base and GST in the Approve dialog (#1814, spec #1812), as an Accountant.

    devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
    devenv.sh run <task> set-password walk-accountant@example.com <pw>
    python3 .claude/skills/verify/bin/walk_expense_bill_details.py --task <task> --password <pw> [--accountant <email>]

Seeds a made-up card spend whose bill was read Mismatched at ₹1,250.00 (`expense_bill_approval_seed.py <stamp>`) and
gives its read fields a made-up supplier, GSTIN, base ₹1,059.32 and GST ₹190.68 (`expense_bill_details_seed.py`).

1. Sidebar Vendor Invoice Recon -> Pending Invoice Approvals -> Credit Card: the bill's row; Approve opens the dialog
   with Supplier name, Supplier GSTIN, Base amount and GST prefilled from the read, and Total (incl. GST) ₹1,250.
2. Base amount and GST cleared -> Approve: refused on screen ("Enter the bill's base amount.", "Enter the bill's GST
   (0 when the bill has none).") and the dialog stays. DB: the bill is still Pending.
3. Base ₹1,250, GST 0, GSTIN cleared -> Approve: the row leaves. DB: Approved by the Accountant, its own total ₹1,250,
   base ₹1,250, GST 0, the supplier name, no GSTIN; the read fields unchanged.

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
GSTIN = "29AAACZ1234Q1ZU"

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


def seeded(stdout: str, marker: str) -> dict:
    return json.loads(next(l for l in stdout.splitlines() if l.startswith(marker + " ")).removeprefix(marker + " "))


def bill_db(out: Path, name: str, bill: str) -> dict:
    """The bill's approval and figures, saved beside the screenshots as `<name>.db.json`."""
    got = seeded(script("expense_bill_details_db.py", bill), "EXPENSE_BILL_DETAILS_DB")
    (out / f"{name}.db.json").write_text(json.dumps(got, indent=2, default=str))
    return got


approval = seeded(script("expense_bill_approval_seed.py", STAMP), "EXPENSE_BILL_APPROVAL_SEED")
details = seeded(script("expense_bill_details_seed.py", approval["bill"]), "EXPENSE_BILL_DETAILS_SEED")
print(f"seeded: {approval} {details}")
supplier = details["read_supplier_name"]

with session(a.task, a.accountant, a.password) as (page, out):
    # 1. Pending Approval -> Credit Card -> the row's Approve: the four fields prefilled from the read.
    sidebar(page, "Vendor Invoice Recon")
    page.get_by_role("button", name="Pending Invoice Approvals").click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name="Credit Card", exact=True).click()
    page.wait_for_load_state("networkidle")
    page.get_by_placeholder(re.compile("search", re.I)).first.fill(approval["holder"])
    row = page.get_by_role("row").filter(has_text=approval["holder"])
    row.first.wait_for(timeout=30_000)
    expect(row.count() == 1, "Credit Card: one row for the seeded bill")
    save(page, out, "01-credit-card-pill")
    row.first.get_by_role("button", name="Approve").scroll_into_view_if_needed()
    row.first.get_by_role("button", name="Approve").click()
    dialog = page.get_by_role("dialog")
    field = {label: dialog.get_by_label(re.compile(rf"^{re.escape(label)}\s*\*?$")) for label in
             ("Supplier name", "Supplier GSTIN", "Base amount", "GST", "Total (incl. GST)")}
    field["Supplier name"].wait_for()
    shown = {label: box.input_value() for label, box in field.items()}
    expect(shown == {"Supplier name": supplier, "Supplier GSTIN": GSTIN, "Base amount": "1059.32", "GST": "190.68",
                     "Total (incl. GST)": "1250"}, f"Approve dialog prefills the read figures: {shown}")
    save(page, out, "02-approve-dialog-prefilled")

    # 2. Without base and GST, Approve is refused and the bill stays Pending.
    field["Base amount"].fill("")
    field["GST"].fill("")
    dialog.get_by_role("button", name="Approve").click()
    page.wait_for_timeout(800)
    text = dialog.inner_text()
    expect("Enter the bill's base amount." in text and "Enter the bill's GST (0 when the bill has none)." in text,
           "Approve refused on screen without base and GST")
    expect(dialog.is_visible(), "the dialog stays open")
    save(page, out, "03-approve-refused")
    got = bill_db(out, "03-approve-refused", approval["bill"])
    expect(got["status"] == "Pending", "DB: the bill is still Pending")

    # 3. GST 0 and no GSTIN: approved with the figures given.
    field["Base amount"].fill("1250")
    field["GST"].fill("0")
    field["Supplier GSTIN"].fill("")
    save(page, out, "04-approve-gst-0")
    dialog.get_by_role("button", name="Approve").click()
    page.get_by_role("row").filter(has_text=approval["holder"]).first.wait_for(state="detached", timeout=30_000)
    expect(page.get_by_role("row").filter(has_text=approval["holder"]).count() == 0, "the approved bill left the list")
    save(page, out, "05-after-approve")
    got = bill_db(out, "05-after-approve", approval["bill"])
    expect((got["status"], got["approved_by"]) == ("Approved", a.accountant), "DB: Approved by the Accountant")
    expect((got["invoice_amount"], got["invoice_base_amount"], got["invoice_gst_amount"], got["supplier_name"],
            got["supplier_gstin"]) == (1250.0, 1250.0, 0.0, supplier, None),
           f"DB: the bill holds the figures given: {got}")
    expect((got["read_base_amount"], got["read_gst_amount"], got["read_supplier_gstin"]) == (1059.32, 190.68, GSTIN),
           "DB: what was read stays apart")
    print(f"evidence: {out}")
