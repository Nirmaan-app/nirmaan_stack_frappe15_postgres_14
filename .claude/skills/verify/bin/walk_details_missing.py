#!/usr/bin/env python3
"""Walk Details missing and Confirm on All Invoices (#1816, spec #1812), as an Accountant.

    devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
    devenv.sh run <task> set-password walk-accountant@example.com <pw>
    python3 .claude/skills/verify/bin/walk_details_missing.py --task <task> --password <pw> [--accountant <email>]

Seeds two made-up Cashbook imports confirmed by the Accountant (`cashbook_bills_seed.py`): the LATE spend's bill is
copied in, approved on arrival by System and read Mismatched, so it has no total, base or GST of its own. Its read
fields get a made-up supplier, GSTIN, base ₹1,059.32 and GST ₹190.68 (`expense_bill_details_seed.py`).

1. Sidebar Vendor Invoice Recon -> All Invoices -> Cashbook -> the Details column's filter -> Details missing: every
   row says Details missing; searched by the LATE spend, its bill is listed with Confirm. DB: it is in Details missing.
2. Confirm: the dialog shows the bill's file beside Supplier name, Supplier GSTIN, Base amount, GST and Total (incl.
   GST), prefilled from the read (the total is the read total, the line amount + ₹50).
3. Base amount and GST cleared -> Confirm: refused on screen, the dialog stays. DB: still in Details missing.
4. Base ₹1,059.32, GST ₹190.68 -> Confirm: the dialog closes and the bill leaves the filtered list. DB: its own
   figures as given; still Approved, auto-approved, by System, on the same moment; no longer in Details missing.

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
LABELS = ("Supplier name", "Supplier GSTIN", "Base amount", "GST", "Total (incl. GST)")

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


def bill_db(out: Path, name: str, bill: str) -> dict:
    """The bill's approval, figures and Details missing membership, saved as `<name>.db.json`."""
    got = answer(script("details_missing_db.py", bill), "DETAILS_MISSING_DB")
    (out / f"{name}.db.json").write_text(json.dumps(got, indent=2))
    return got["bills"][bill]


seeded = answer(script("cashbook_bills_seed.py", STAMP, a.accountant), "CASHBOOK_BILLS_SEED")
late_doctype, late_expense, _ = seeded["LATE"]
[bill] = answer(script("expense_bills_db.py", late_doctype, late_expense), "EXPENSE_BILLS_DB")[late_expense]["bills"]
details = answer(script("expense_bill_details_seed.py", bill["name"]), "EXPENSE_BILL_DETAILS_SEED")
print(f"seeded: {late_expense} {bill['name']} {details}")
supplier, read_total = details["read_supplier_name"], float(bill["read_total"])

with session(a.task, a.accountant, a.password) as (page, out):
    before = bill_db(out, "00-seeded", bill["name"])
    expect((before["status"], before["auto_approved"], before["approved_by"]) == ("Approved", 1, "System"),
           "DB: the import bill was approved on arrival by System")
    expect(before["details_missing"] and before["invoice_amount"] == 0, "DB: it has no total of its own: Details missing")

    # In vite's dev mode `SITEURL` is http://localhost:8000 (the main bench, not this env), so the bill's file is
    # served from the same path on the env's own origin, as production's `SITEURL` (the page's origin) would.
    origin = re.match(r"^https?://[^/]+", page.url).group(0)
    page.route(re.compile(r"^http://localhost:8000/"), lambda route: route.fulfill(
        response=page.request.get(origin + route.request.url.removeprefix("http://localhost:8000"))))

    # 1. All Invoices -> Cashbook -> the Details filter.
    sidebar(page, "Vendor Invoice Recon")
    page.get_by_role("button", name="All Invoices").click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name="Cashbook", exact=True).click()
    page.wait_for_load_state("networkidle")
    head = page.locator("thead th").filter(has_text=re.compile(r"^\s*Details")).first
    head.locator("svg").first.click()
    page.get_by_role("option", name=re.compile("Details missing")).click()
    page.keyboard.press("Escape")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1500)
    rows = page.locator("tbody tr")
    texts = [rows.nth(i).inner_text() for i in range(rows.count())]
    expect(texts and all("Details missing" in t for t in texts),
           f"the Details missing filter: every one of the {len(texts)} rows on the page says Details missing")
    save(page, out, "01-details-missing-filter")
    page.get_by_placeholder(re.compile("search", re.I)).first.fill(late_expense)
    page.wait_for_load_state("networkidle")
    row = page.get_by_role("row").filter(has_text=late_expense)
    row.first.wait_for(timeout=30_000)
    expect(row.count() == 1 and "Details missing" in row.first.inner_text(), "the LATE spend's bill is listed")
    save(page, out, "02-the-bill-listed")

    # 2. Confirm: the file beside the prefilled figures.
    row.first.get_by_role("button", name="Confirm").scroll_into_view_if_needed()
    row.first.get_by_role("button", name="Confirm").click()
    dialog = page.get_by_role("dialog")
    field = {label: dialog.get_by_label(re.compile(rf"^{re.escape(label)}\s*\*?$")) for label in LABELS}
    field["Supplier name"].wait_for(timeout=30_000)
    shown_file = dialog.locator("img, iframe").first
    shown_file.wait_for(timeout=30_000)
    page.wait_for_load_state("networkidle")
    loaded = shown_file.evaluate("el => el.tagName === 'IFRAME' || (el.complete && el.naturalWidth > 0)")
    expect(shown_file.is_visible() and loaded, "the Confirm view shows the bill's file, loaded")
    shown = {label: box.input_value() for label, box in field.items()}
    expect(shown["Supplier name"] == supplier and shown["Supplier GSTIN"] == GSTIN and shown["Base amount"] == "1059.32"
           and shown["GST"] == "190.68" and float(shown["Total (incl. GST)"]) == read_total,
           f"Confirm prefills the read figures: {shown}")
    save(page, out, "03-confirm-view")

    # 3. Without base and GST, Confirm is refused.
    field["Base amount"].fill("")
    field["GST"].fill("")
    dialog.get_by_role("button", name="Confirm").click()
    page.wait_for_timeout(800)
    text = dialog.inner_text()
    expect("Enter the bill's base amount." in text and "Enter the bill's GST (0 when the bill has none)." in text,
           "Confirm refused on screen without base and GST")
    expect(dialog.is_visible(), "the dialog stays open")
    save(page, out, "04-confirm-refused")
    expect(bill_db(out, "04-confirm-refused", bill["name"])["details_missing"], "DB: still in Details missing")

    # 4. Confirm with the figures: the bill leaves the list, its approval untouched.
    field["Base amount"].fill("1059.32")
    field["GST"].fill("190.68")
    field["Total (incl. GST)"].fill("1250")
    save(page, out, "05-confirm-filled")
    dialog.get_by_role("button", name="Confirm").click()
    dialog.wait_for(state="hidden", timeout=30_000)
    page.get_by_role("row").filter(has_text=late_expense).first.wait_for(state="detached", timeout=30_000)
    expect(page.get_by_role("row").filter(has_text=late_expense).count() == 0, "the confirmed bill left the list")
    save(page, out, "06-after-confirm")
    got = bill_db(out, "06-after-confirm", bill["name"])
    expect((got["invoice_amount"], got["invoice_base_amount"], got["invoice_gst_amount"], got["supplier_name"],
            got["supplier_gstin"]) == (1250.0, 1059.32, 190.68, supplier, GSTIN), f"DB: the figures given: {got}")
    expect({k: got[k] for k in ("status", "auto_approved", "approved_by", "approved_on")}
           == {k: before[k] for k in ("status", "auto_approved", "approved_by", "approved_on")},
           "DB: the approval is as it was (Approved, auto-approved, by System, same moment)")
    expect(not got["details_missing"], "DB: no longer in Details missing")
    print(f"evidence: {out}")
