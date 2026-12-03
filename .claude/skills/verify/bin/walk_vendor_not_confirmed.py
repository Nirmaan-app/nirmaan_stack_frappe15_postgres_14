#!/usr/bin/env python3
"""Walk Vendor not confirmed and its Confirm on All Invoices (#1820, spec #1812), as an Accountant.

    devenv.sh script <task> .claude/skills/verify/bin/office_rent_seed.py      # once per env: the free Accountant
    devenv.sh run <task> set-password walk-accountant@example.com <pw>
    python3 .claude/skills/verify/bin/walk_vendor_not_confirmed.py --task <task> --password <pw> [--accountant <email>]

Seeds two made-up Cashbook imports confirmed by the Accountant (`cashbook_bills_seed.py`): the LATE spend's bill is
copied in, approved on arrival by System and read Mismatched. Its read fields get a made-up supplier and a made-up
GSTIN no Vendor holds (`vendor_not_confirmed_seed.py`), so it is Vendor not confirmed.

1. DB: the bill is in Details missing as Vendor not confirmed, links no Vendor, and no Vendor holds its GSTIN.
2. Sidebar Vendor Invoice Recon -> All Invoices -> Cashbook -> the Details column's filter -> Details missing,
   searched by the LATE spend: its row says Details missing and Vendor not confirmed; its Vendor column shows "--".
3. Confirm: the dialog says Vendor: Vendor not confirmed, with the read supplier name and GSTIN prefilled.
4. Base, GST and total given -> Confirm: the dialog closes and the bill leaves the filtered list.
5. The Details filter cleared, searched by the LATE spend: the row's Vendor column names the new Expense Vendor (the
   supplier name). DB: the bill links a new Expense Vendor `VEN-Expense-####` named with the supplier name and
   holding the GSTIN (the only Vendor that does); it is no longer in Details missing; its approval is as it was.
6. Its Confirm view (the dialog is reachable only from the list, so the view is read through the same endpoint the
   dialog reads) names that Vendor.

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
LABELS = ("Supplier name", "Supplier GSTIN", "Base amount", "GST", "Total (incl. GST)")
CONFIRM_VIEW = "/api/method/nirmaan_stack.api.expenses.expense_bill_approval.get_expense_bill_to_confirm"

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


def bill_db(out: Path, name: str) -> dict:
    """The bill's approval, Vendor and list membership, saved as `<name>.db.json`."""
    got = answer(script("vendor_not_confirmed_db.py", bill["name"], gstin), "VENDOR_NOT_CONFIRMED_DB")
    (out / f"{name}.db.json").write_text(json.dumps(got, indent=2))
    return got


def toggle_details_filter(page) -> None:
    head = page.locator("thead th").filter(has_text=re.compile(r"^\s*Details")).first
    # An active filter's icon bounces (never "stable"), so the click is forced.
    head.locator("svg").first.click(force=True)
    page.get_by_role("option", name=re.compile("Details missing")).click()
    page.keyboard.press("Escape")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(1500)


def search(page, text: str):
    box = page.get_by_placeholder(re.compile("search", re.I)).first
    box.fill("")
    box.fill(text)
    page.wait_for_load_state("networkidle")
    row = page.get_by_role("row").filter(has_text=text)
    row.first.wait_for(timeout=30_000)
    return row


def vendor_cell(page, row) -> str:
    """The text of `row`'s cell under the Vendor header."""
    headers = [h.strip() for h in page.locator("thead th").all_inner_texts()]
    index = next(i for i, h in enumerate(headers) if h == "Vendor")
    return row.first.locator("td").nth(index).inner_text().strip()


seeded = answer(script("cashbook_bills_seed.py", STAMP, a.accountant), "CASHBOOK_BILLS_SEED")
late_doctype, late_expense, _ = seeded["LATE"]
[bill] = answer(script("expense_bills_db.py", late_doctype, late_expense), "EXPENSE_BILLS_DB")[late_expense]["bills"]
read = answer(script("vendor_not_confirmed_seed.py", bill["name"], STAMP), "VENDOR_NOT_CONFIRMED_SEED")
supplier, gstin = read["read_supplier_name"], read["read_supplier_gstin"]
print(f"seeded: {late_expense} {bill['name']} {read}")

with session(a.task, a.accountant, a.password) as (page, out):
    # 1. The seeded bill waits as Vendor not confirmed.
    before = bill_db(out, "00-seeded")
    expect((before["status"], before["approved_by"], before["bill_check"]) == ("Approved", "System", "Mismatched"),
           "DB: the import bill was approved on arrival by System and read Mismatched")
    expect(before["vendor_not_confirmed"] and before["vendor"] is None and before["vendors_holding_gstin"] == [],
           f"DB: Vendor not confirmed, no Vendor, none holds {gstin}")

    # In vite's dev mode `SITEURL` is http://localhost:8000 (the main bench, not this env), so the bill's file is
    # served from the same path on the env's own origin, as production's `SITEURL` (the page's origin) would.
    origin = re.match(r"^https?://[^/]+", page.url).group(0)
    page.route(re.compile(r"^http://localhost:8000/"), lambda route: route.fulfill(
        response=page.request.get(origin + route.request.url.removeprefix("http://localhost:8000"))))

    # 2. All Invoices -> Cashbook -> the Details filter, the bill's row.
    sidebar(page, "Vendor Invoice Recon")
    page.get_by_role("button", name="All Invoices").click()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name="Cashbook", exact=True).click()
    page.wait_for_load_state("networkidle")
    toggle_details_filter(page)
    row = search(page, late_expense)
    text = row.first.inner_text()
    expect(row.count() == 1 and "Details missing" in text and "Vendor not confirmed" in text,
           "the row says Details missing and Vendor not confirmed")
    expect(vendor_cell(page, row) == "--", "the row's Vendor column shows none")
    save(page, out, "01-vendor-not-confirmed-row")

    # 3. Confirm: the Vendor not confirmed, the read supplier and GSTIN prefilled.
    row.first.get_by_role("button", name="Confirm").scroll_into_view_if_needed()
    row.first.get_by_role("button", name="Confirm").click()
    dialog = page.get_by_role("dialog")
    field = {label: dialog.get_by_label(re.compile(rf"^{re.escape(label)}\s*\*?$")) for label in LABELS}
    field["Supplier name"].wait_for(timeout=30_000)
    expect("Vendor: Vendor not confirmed" in dialog.inner_text(), "the dialog says Vendor: Vendor not confirmed")
    expect(field["Supplier name"].input_value() == supplier and field["Supplier GSTIN"].input_value() == gstin,
           "the read supplier name and GSTIN are prefilled")
    save(page, out, "02-confirm-view")

    # 4. Confirm with the figures: the bill leaves the list.
    field["Base amount"].fill("1000")
    field["GST"].fill("180")
    field["Total (incl. GST)"].fill("1180")
    save(page, out, "03-confirm-filled")
    dialog.get_by_role("button", name="Confirm").click()
    dialog.wait_for(state="hidden", timeout=30_000)
    page.get_by_role("row").filter(has_text=late_expense).first.wait_for(state="detached", timeout=30_000)
    expect(page.get_by_role("row").filter(has_text=late_expense).count() == 0, "the confirmed bill left the list")
    save(page, out, "04-after-confirm")

    # 5. The bill now shows its new Expense Vendor.
    # The list keeps its filter and search in the URL: open it again without the Details filter, searched by Expense.
    url = re.sub(r"&all_expense_bills_cashbook_filters=[^&]*", "", page.url)
    url = re.sub(r"all_expense_bills_cashbook_searchBy=[^&]*", "all_expense_bills_cashbook_searchBy=expense", url)
    page.goto(url)
    page.wait_for_load_state("networkidle")
    row = page.get_by_role("row").filter(has_text=late_expense)
    row.first.wait_for(timeout=30_000)
    expect(vendor_cell(page, row) == supplier, f"the row's Vendor column names the new Expense Vendor: {supplier}")
    expect("Vendor not confirmed" not in row.first.inner_text(), "the row no longer says Vendor not confirmed")
    save(page, out, "05-the-bill-and-its-vendor")
    got = bill_db(out, "05-after-confirm")
    vendor = got["vendor_doc"] or {}
    expect(vendor.get("name", "").startswith("VEN-Expense-") and vendor.get("vendor_type") == "Expense Vendor"
           and vendor.get("vendor_name") == supplier and vendor.get("vendor_gst") == gstin,
           f"DB: the bill links a new Expense Vendor named with the supplier, holding the GSTIN: {vendor}")
    expect([v["name"] for v in got["vendors_holding_gstin"]] == [vendor.get("name")], "DB: the only Vendor of the GSTIN")
    expect(not got["details_missing"] and not got["vendor_not_confirmed"], "DB: no longer in Details missing")
    expect({k: got[k] for k in ("status", "auto_approved", "approved_by", "approved_on")}
           == {k: before[k] for k in ("status", "auto_approved", "approved_by", "approved_on")},
           "DB: the approval is as it was (Approved, by System, same moment)")

    # 6. The Confirm view names the Vendor too.
    view = page.request.get(f"{origin}{CONFIRM_VIEW}", params={"bill": bill["name"]}).json()["message"]
    (out / "06-confirm-view.json").write_text(json.dumps(view, indent=2))
    expect((view["vendor"], view["vendor_name"], view["vendor_not_confirmed"]) == (vendor["name"], supplier, 0),
           f"the Confirm view names the Vendor: {view['vendor']} {view['vendor_name']}")
    print(f"evidence: {out}")
