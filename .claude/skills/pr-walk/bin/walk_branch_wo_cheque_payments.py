"""Walk branch feat/wo-cheque-payments (Work Order payments by cheque, TDS taken from the cheque: ADR-0035
Amendment D) on its env and on an env of develop, before vs after. The branch has no PR.

    python3 .claude/skills/pr-walk/bin/walk_branch_wo_cheque_payments.py <out dir> --after <env> --before <env> \
        [--password <pw>] [--sides before after] [--before-text <file>] [--only c16] [--dry] [--recheck]
    python3 .claude/skills/pr-walk/bin/walk_branch_wo_cheque_payments.py <merged dir> --after <env> --before <env> \
        --merge <first walk dir> <c16 walk dir>

`--only c16` walks claim 16 alone (the Administrator system account's, a Procurement Executive's and the
Accountant's GST screens, and a rolled-back DB script of the server's direct GST cheque). `--merge` puts that run's
c16 into a copy of a full run, keeping the full run's step numbers.

Run it from the checkout root with both envs served (`devenv.sh serve <env>`), with plain `python3` where Playwright
sits in the user's site-packages. The users are read at run time with the verify skill's `free_users.py`: the first
unlocked Procurement Executive (requests), Admin (L1: approves, Edit Vendor, cancels a cheque, raises one born
Approved) and Accountant (Cheque Tracker, bank import); each gets `--password` on that env.

Every record is picked by query from the env's own data before anything is written (`PICK`): Approved Work Orders
the Procurement Executive sees, whose payment summary has room under the base cap, whose invoice check passes, with
no payment waiting, and whose vendor has a Payee. Slots: A..H ordinary vendor-borne Work Orders (a vendor rate,
categories not Misc / Transport); C and I share one vendor (the rate edit of claim 7 and the Online check of claim 15
read the same edit); D a vendor with no rate; M a Misc / Transport-only Work Order; P a PO with a Created term. The
expected TDS of each request is read from the server's own forecast as the Procurement Executive, at the start.
A vendor rate edited on screen is put back at the end with a DB write (teardown on the throwaway env).

The before side (develop) has no Work Order cheques: its steps show Online only, the Online request with its rate
edit (approval takes the day's rate), Company Bears TDS after approval, and the PO dialog the after side must match.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import traceback
import zlib
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
VERIFY = ROOT / ".claude/skills/verify/bin"
sys.path.insert(0, str(VERIFY))
sys.path.insert(0, str(HERE))
from drive import session, sidebar  # noqa: E402
from record import Walk, box_of, on_screen, pin  # noqa: E402

DEVENV = str(ROOT / "scripts/devenv/devenv.sh")
FORECAST = "**/api/method/nirmaan_stack.api.payments.tds_forecast.forecast_work_order_tds*"
PHOTO_READ = "**/api/method/nirmaan_stack.api.payment_autofill.extract_payment_fields*"
PE, ADMIN, ACC = "Procurement Executive", "Admin", "Accountant"
SYS = "Administrator"   # the system account: the one user the server lets raise a GST payment directly
PROFILES = {PE: "Nirmaan Procurement Executive Profile", ADMIN: "Nirmaan Admin Profile",
            ACC: "Nirmaan Accountant Profile"}
AMOUNT = 30_000

ap = argparse.ArgumentParser()
ap.add_argument("out")
ap.add_argument("--after", required=True, help="the env on the branch")
ap.add_argument("--before", required=True, help="the env on develop at the branch's base")
ap.add_argument("--password", default="WalkPw-WoChq")
ap.add_argument("--sides", nargs="+", default=["before", "after"], choices=["before", "after"])
ap.add_argument("--before-text", metavar="FILE",
                help="with --sides after: the develop PO dialog's text from an earlier run's po-dialog-before.txt, "
                     "for c14's text-and-order comparison (the before side is not walked)")
ap.add_argument("--dry", action="store_true", help="pick the records and print them; write nothing")
ap.add_argument("--recheck", action="store_true",
                help="re-read the DB checks of an earlier run in <out dir> (its walk.json and state.json): c10 by "
                     "cheque number and the before side's PO-term endpoint on a term still Created; no screen")
ap.add_argument("--only", choices=["c16"], help="walk this one claim alone into <out dir>")
ap.add_argument("--merge", nargs=2, metavar=("FIRST_WALK", "C16_WALK"),
                help="no screen: copy FIRST_WALK into <out dir> and put C16_WALK's c16 in it (its steps numbered on "
                     "after FIRST_WALK's last); FIRST_WALK is only read")
a = ap.parse_args()
ENVS = {"after": a.after, "before": a.before}
out = Path(a.out).expanduser()
out.mkdir(parents=True, exist_ok=True)
os.environ["VERIFY_OUT"] = str(out / "drive")
head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short=9", "HEAD"], capture_output=True, text=True,
                      check=True).stdout.strip()

w = Walk(out, pr={"number": "feat/wo-cheque-payments", "title": "Work Order payments by cheque, TDS taken from the "
                  "cheque (ADR-0035 Amendment D)", "url": "", "author": "", "head": head, "base": "53a0f316b"},
         envs=ENVS, data_note="test copies of the production backup of 2026-11-28 (one per env)")

w.change("c1", "1 · Work Order Request Payment offers Online / Cheque",
         "Before: Online only. Cheque mode opens with \"Write the cheque for ₹…\" and how it is made up, above the "
         "cheque photo.")
w.change("c2", "2 · Rule 1: a Vendor cheque is the request less the TDS, within ₹2",
         "\"Must be ₹…\" and Confirm disabled when off; \"Matches\" when right; the server refuses the same.")
w.change("c3", "3 · The Vendor / Company choice",
         "On an ordinary Work Order whose vendor has a rate. Company makes the cheque the whole amount, which must be "
         "exact (₹1 short: \"Must be\"); the payment's timeline says the company bears the TDS.")
w.change("c4", "4 · Rule 2, Vendor: approval withholds what the cheque left off",
         "The approve dialog says \"₹… requested · ₹… TDS (…%) is withheld on approval\"; approval records request − "
         "cheque Borne By Vendor; the payment becomes the cheque, moves to Reconciliation Pending; the cheque is Issued "
         "in the Cheque Tracker.")
w.change("c5", "5 · Rule 2, Company: the company pays the TDS on top",
         "The approve dialog says \"… is paid by the company on top\"; the payment stays whole, its row is Borne By "
         "Company. Once approved (Reconciliation Pending) it is not listed in Transaction Details: it is in the "
         "\"Cheque Pending\" hover and the cheques card, and Company Bears TDS is offered nowhere for it; once the "
         "bank import makes it Paid it is listed, with no Company Bears TDS (before: Online's Company Bears TDS after "
         "approval is how Company was reached).")
w.change("c6", "6 · A Misc / Transport-only Work Order",
         "The whole amount, no Vendor / Company choice shown, the TDS is the company's.")
w.change("c7", "7 · Q1: the request-day TDS holds when the vendor's rate changes",
         "Edit Vendor after the request: the request-day figure still shows in the WO page's \"Cheque Pending\" "
         "hover (the cheque amount: the waiting row itself is hidden now) and the approve dialog, and approval records "
         "it. Before: Online takes the approval-day rate.")
w.change("c8", "8 · Q2: no rate at the request, a rate at approval",
         "The payment stays whole and the TDS row is Borne By Company.")
w.change("c9", "9 · The Work Order page hides a waiting cheque payment, badges it, and shows the new cheque at once",
         "Transaction Details does not list a waiting cheque payment (the PO rule, owner 2026-12-01); its header shows "
         "\"Cheque Pending 1\" and the hover lists the cheque at the request's to-be-paid with its status (before: no "
         "cheque payments existed, no badge); the cheques card is \"Cheques issued for this WO\" and shows a new cheque "
         "right after the request, without a reload.")
w.change("c10", "10 · The bank import clears a Work Order cheque; G1 brings a waiting one forward",
         "Accountant, Bulk Import Transactions › Import statement (an ICICI statement made at run time): an approved "
         "cheque clears (payment Paid, cheque Cleared). G1: a cheque the bank paid while its payment was still "
         "Requested is approved (TDS from the cheque), Paid and Cleared instead of Mismatched.")
w.change("c11", "11 · G3: a cancelled Work Order cheque the bank pays anyway",
         "The import's line says \"Check for double payment: …\" naming the Work Order's later payment.")
w.change("c12", "12 · G5: the TDS forecast failing says so, with Retry",
         "\"The TDS could not be worked out…\" with Retry; Retry brings the cheque box back.")
w.change("c13", "13 · G8: a born-Approved cheque records exactly what it left off",
         "An Admin (holds L1) raises a ₹29,401 cheque on ₹30,000 at 2%: born Approved, ₹599 Vendor, payment ₹29,401.")
w.change("c14", "14 · PO payments unchanged",
         "The PO page's Request Payment in Cheque mode reads exactly as on develop (text and order) with its soft ±₹2 "
         "warning; the PO page's Transaction Details still hides a waiting cheque payment and now shows the "
         "\"Cheque Pending\" badge with its count, the hover listing it at its stored amount (before: no badge); the "
         "PO-term endpoint "
         "refuses a Work Order cheque (no screen calls it for a Work Order: shown with a DB script).")
w.change("c15", "15 · Online Work Order payments unchanged",
         "The same TDS line in the dialog, the approval-day rate, and Company Bears TDS still offered.")
w.change("c16", "16 · A GST payment by cheque: the whole amount, no TDS",
         "A GST payment is never taxed, so a GST cheque is the whole amount, exactly. No screen makes one, before or "
         "after: Pay for GST sends a GST request to the Accountant with no Mode of Payment, for everyone, the "
         "Administrator system account included, and the Accountant's Approve makes an Online GST payment. Only the "
         "server lets the Administrator account raise a GST payment directly, by cheque (a rolled-back DB script).")
w.change("c17", "17 · Bulk approve of a Work Order cheque",
         "Bulk approve takes its TDS from the cheque and moves it on.")
w.change("c18", "18 · Cheque Pending badge: count, hover, click",
         "With a waiting cheque payment the WO page's badge count is the DB count of its cheque payments not Paid / "
         "Rejected and the hover's total their sum; a click scrolls the \"Cheques issued for this WO\" card into view "
         "and leaves no focus ring; Tab shows a thin ring and Enter scrolls. No waiting cheque payment: no badge. "
         "Before: no badge.")
w.change("c19", "19 · A cheque payment joins Transaction Details once Paid or Rejected",
         "After the bank import makes a WO cheque payment Paid, the WO page lists it (cheque chip, To be paid = the "
         "cheque) and the badge count drops by one per cheque of that WO the import paid (or goes). A Rejected cheque "
         "payment (rejected by the Admin's Cancel cheque) is listed with its reason.")


# ---------------------------------------------------------------- helpers

def py(task: str, label: str, source: str, *args: str) -> dict:
    """Run `source` on the env with its site connected; keep the script and its output under db/; its last JSON
    line."""
    (out / "db").mkdir(exist_ok=True)
    src = out / "db" / f"{label}.py"
    src.write_text(source)
    res = subprocess.run([DEVENV, "script", task, str(src), *args], capture_output=True, text=True, timeout=600)
    (out / "db" / f"{task}-{label}-{len(list((out / 'db').iterdir()))}.txt").write_text(
        " ".join(args) + "\n\n" + res.stdout + res.stderr)
    line = next((ln for ln in reversed(res.stdout.splitlines()) if ln.startswith("{")), None)
    if line is None:
        raise RuntimeError(f"{label} on {task} printed no JSON:\n{res.stdout[-800:]}\n{res.stderr[-800:]}")
    return json.loads(line)


def users(task: str) -> dict:
    """The first unlocked user of each walk role, from free_users.py, each with the walk's password."""
    res = subprocess.run([DEVENV, "script", task, str(VERIFY / "free_users.py"), *PROFILES.values()],
                         capture_output=True, text=True, timeout=300)
    found = {}
    for role, profile in PROFILES.items():
        m = re.search(rf"^{re.escape(profile)}\s+(\S+@\S+)$", res.stdout, re.M)
        if not m:
            raise RuntimeError(f"free_users.py lists no {profile} on {task}:\n{res.stdout[-600:]}")
        found[role] = m.group(1)
        subprocess.run([DEVENV, "run", task, "set-password", found[role], a.password], check=True,
                       capture_output=True)
    return found


def rs(n: float, paise: bool = True) -> str:
    """₹ in Indian grouping, as formatToIndianRupee (paise) or formatToRoundedIndianRupee shows it."""
    whole, frac = f"{abs(n):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    text = ",".join(([head] if head else []) + groups + [tail])
    return ("-" if n < 0 else "") + "₹" + text + (f".{frac}" if paise else "")


def pct(rate: float) -> str:
    return f"{rate:g}"


def photo() -> str:
    """A small PNG of its own for the cheque photo (Frappe reuses the URL of a File with the same bytes)."""
    wd, ht = 40, 20
    raw = b"".join(b"\x00" + bytes([random.randrange(256)]) * (wd * 3) for _ in range(ht))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    path = out / "files" / f"cheque-{random.randrange(10**9)}.png"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", wd, ht, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return str(path)


def cheque_no() -> str:
    return str(random.randrange(10**5, 10**6))


def wstep(page, cid, side, role, user, caption, click=None, pins=(), settle_ms=1200):
    """w.step, less any note pin that a scrolling dialog left off this screenshot (a must pin is kept, so it still
    stops the walk when it is not on screen)."""
    anchor = click if click is not None else next((p["target"] for p in pins if not isinstance(p["target"], dict)), None)
    if anchor is not None:
        box_of(anchor)
    vp = page.viewport_size
    keep = []
    for p in pins:
        b = p["target"] if isinstance(p["target"], dict) else box_of(p["target"], scroll=False)
        if p["kind"] == "must" or b is None or on_screen(b, vp) is not None:
            keep.append(p)
        else:
            w.check(cid, role, f"note pin \"{p['text']}\" on: {caption[:80]}", "off this screenshot, so not drawn",
                    True, kind="info")
    return w.step(page, cid, side, role, user, caption, click=click, pins=keep, settle_ms=settle_ms)


def tall(page) -> None:
    page.set_viewport_size({"width": 1440, "height": 1300})


def settle(page, ms: int = 1500) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(ms)


def loaded(page) -> None:
    page.get_by_text("Loading data...").wait_for(state="hidden", timeout=60_000)
    settle(page)


def find_in_list(page, label: str, field: str, value: str, link_prefix: str):
    """Sidebar <label> › All … › search by <field>: the row's link to `value`."""
    sidebar(page, label)
    page.get_by_role("button", name=re.compile(r"^All (WO|POs)\s*\d+$")).click()
    page.locator(f"a[href*='{link_prefix}']").first.wait_for(timeout=60_000)
    page.get_by_role("combobox").filter(has_text=re.compile(r"^Item in")).click()
    page.get_by_role("option", name=field, exact=True).click()
    page.get_by_role("textbox", name=re.compile(rf"^Search by {field}")).fill(value)
    link = page.locator(f"a[href*='{link_prefix}{value.replace('/', '&=')}']").first
    link.wait_for(timeout=30_000)
    return link


def open_wo(page, cid, side, role, user, wo, why=""):
    link = find_in_list(page, "Work Orders", "WO ID", wo, "/service-requests/")
    wstep(page, cid, side, role, user, f"Work Orders › All WO, searched by WO ID: open {wo}{why}.", click=link)
    loaded(page)


def txn_card(page):
    return page.locator("div.rounded-lg, div.rounded-xl").filter(
        has=page.get_by_text("Transaction Details", exact=True)).last


def txn_row(page, *texts):
    row = page.get_by_role("row")
    for t in texts:
        row = row.filter(has_text=t)
    return row


def online_row(page, *texts):
    """A Transaction Details row of an Online payment: no cheque chip."""
    return txn_row(page, *texts).filter(has_not_text="Cheque")


def cheques_card(page):
    """The Work Order page's cheques card: the nearest card around its title."""
    return page.get_by_text(re.compile(r"^(Cheques issued for|Security Deposits for) this WO$")).first.locator(
        "xpath=ancestor::div[contains(@class, 'shadow')][1]")


def request_dialog(page, cid, side, role, user, wo, caption):
    btn = txn_card(page).get_by_role("button", name="Request Payment")
    if not btn.count():
        btn = page.get_by_role("button", name="Request Payment")
    wstep(page, cid, side, role, user, caption, click=btn.first)
    dlg = page.get_by_role("alertdialog")
    dlg.wait_for()
    settle(page)
    return dlg


def type_amount(page, dlg, amount):
    dlg.locator("input[type=number]").first.fill(str(amount))
    settle(page, 1200)


def mode_cheque(dlg):
    return dlg.locator("label[for=pay-mode-cheque]")


def box(dlg):
    return dlg.locator("div.rounded-md.border").filter(has_text="Write the cheque for").last


def fill_cheque(page, dlg, amount, no):
    dlg.locator("input[type=file]").set_input_files(photo())
    dlg.get_by_text("Uploading...").wait_for(state="hidden", timeout=30_000)
    dlg.get_by_text("Reading the photo...").wait_for(state="hidden", timeout=30_000)
    settle(page, 800)
    dlg.locator("#cheque-no").fill(no)
    dlg.locator("#cheque-date").fill(date.today().isoformat())
    dlg.locator("#cheque-amount").fill(str(amount))
    settle(page, 1200)


def confirm(dlg):
    return dlg.get_by_role("button", name="Confirm", exact=True)


def submit(page, dlg, cid, side, role, user, caption, pins=()):
    wstep(page, cid, side, role, user, caption, click=confirm(dlg), pins=list(pins))
    dlg.wait_for(state="hidden", timeout=30_000)
    settle(page)


def hint(dlg):
    return dlg.locator("#cheque-amount").locator("xpath=..").locator("p").last


def rr(n: float) -> str:
    """₹ as formatToRoundedIndianRupee shows it (rounded to the rupee): the badge's hover and the payment table."""
    return rs(round(float(n)), False)


def badge(page):
    """Transaction Details' "Cheque Pending" badge (role button; its aria-label starts "N cheque payment(s) pending")."""
    return page.get_by_role("button", name=re.compile(r"cheque payments? pending"))


def badge_count(page):
    """The number in the badge's pill, or None when there is no badge."""
    b = badge(page)
    if not b.count():
        return None
    m = re.search(r"(\d+)\s*$", b.first.inner_text().strip())
    return int(m.group(1)) if m else -1


def txn_title(page):
    """The Transaction Details card's title (the WO page's Card is rounded-sm, which txn_card does not match)."""
    return page.get_by_text("Transaction Details", exact=True).first


def tip(page):
    return page.locator("[data-radix-popper-content-wrapper]").filter(has_text="pending").first


def hover_badge(page) -> str:
    """Hover the badge; the tooltip's lines, each once (Radix also renders a hidden copy for screen readers)."""
    b = badge(page).first
    b.scroll_into_view_if_needed()
    b.hover()
    tip(page).wait_for(timeout=10_000)
    tip(page).evaluate("e => Promise.all(e.getAnimations({subtree: true}).map(a => a.finished))")
    page.wait_for_timeout(200)
    lines = []
    for ln in tip(page).inner_text().splitlines():
        if ln.strip() and ln.strip() not in lines:
            lines.append(ln.strip())
    return "\n".join(lines)


def hover_want(cid, role, pend, no) -> str:
    """The hover's line for cheque `no`, from the same pending() read the badge count comes from: its cheque line's
    amount and its status. With no DB row the check fails (no status is assumed)."""
    p = next((p for p in pend if p.get("cheque_no") == no), None)
    w.check(cid, role, f"DB: cheque {no}'s payment is among the record's waiting cheque payments",
            f"{p.get('status')} {cheque_amount(p)}" if p else f"no row among {len(pend)}", p is not None)
    return f"Cheque {no} · {rr(cheque_amount(p))} · {p['status']}" if p else f"Cheque {no} · (no DB row)"


def txn_shown(page, cid, role) -> bool:
    """Check Transaction Details rendered (its header), so a row counted as absent is absent, not unrendered."""
    try:
        txn_title(page).wait_for(timeout=15_000)
        ok = True
    except Exception:
        ok = False
    w.check(cid, role, "Transaction Details rendered (its header is on the page)", "header shown" if ok else
            "no header", ok)
    return ok


def badge_step(page, cid, side, role, user, caption, expect_n, wants=(), click=None) -> str:
    """Check the badge's count against `expect_n` (a DB count), hover it, check each `wants` line is in the hover, and
    shoot the hover. With no badge, a must pin on the card. The hover text, or ""."""
    n = badge_count(page)
    w.check(cid, role, f"the Transaction Details header shows \"Cheque Pending {expect_n}\" (DB count)",
            "no badge" if n is None else f"Cheque Pending {n}", n == expect_n)
    if n is None:
        wstep(page, cid, side, role, user, caption + " No Cheque Pending badge.",
              pins=[pin(txn_title(page), "no Cheque Pending badge",
                        "must")])
        return ""
    text = hover_badge(page)
    flat = " / ".join(text.splitlines())
    for want in wants:
        w.check(cid, role, f"the badge's hover text (in the DOM) lists \"{want}\"", flat[:400], want in text)
    shown = tooltip_on_screen(page)
    w.check(cid, role, "the hover shows on screen (the tooltip's box is inside the viewport)", shown[1], shown[0])
    if shown[0]:
        pins = [pin(tip(page), "the hover", "info"), pin(badge(page), f"Cheque Pending {n}", "info")]
    else:
        pins = [pin(badge(page), "hovered: no tooltip shows (it sits off screen, never positioned)", "must")]
    wstep(page, cid, side, role, user, caption + ("" if shown[0] else " The hover text is in the page but the "
          "tooltip is never placed on screen: nothing shows beside the badge."), click=click, pins=pins)
    return text


def tooltip_on_screen(page) -> tuple:
    """(is the hovered tooltip inside the viewport, what was seen). Radix leaves an unplaced popper at
    translate(0, -200%), above the page, when it has no anchor element to place it against."""
    t = tip(page)
    b = t.bounding_box()
    tr = t.evaluate("e => e.style.transform")
    ok = b is not None and on_screen({"x": b["x"], "y": b["y"], "w": b["width"], "h": b["height"]},
                                     page.viewport_size) is not None
    return ok, f"tooltip box {None if b is None else {k: round(v) for k, v in b.items()}}, transform {tr!r}"


def no_badge(page, cid, side, role, user, caption, kind="must") -> None:
    txn_shown(page, cid, role)
    n = badge_count(page)
    w.check(cid, role, f"{side}: no \"Cheque Pending\" badge in the Transaction Details header",
            "no badge" if n is None else f"Cheque Pending {n}", n is None, kind=kind)
    wstep(page, cid, side, role, user, caption, pins=[pin(
        txn_title(page),
        "no Cheque Pending badge" if n is None else f"badge shown: {n}", "info" if n is None else "must")])


def shadow(loc) -> str:
    return loc.first.evaluate("e => getComputedStyle(e).boxShadow")


def ring_px(box_shadow: str) -> float:
    """The widest spread among a computed box-shadow's layers: a Tailwind ring is a spread-only shadow, so 0 means
    no ring is drawn (ring-0 still leaves 0px layers in the computed value)."""
    widest = 0.0
    for layer in re.split(r",(?![^(]*\))", box_shadow or ""):
        px = [float(x) for x in re.findall(r"(-?[\d.]+)px", layer)]
        if len(px) >= 4:
            widest = max(widest, px[3])
    return widest


def in_view(page, loc) -> tuple:
    """(is the element's top inside the viewport, its top in px)."""
    b = loc.first.bounding_box()
    vh = page.viewport_size["height"]
    return (b is not None and -5 <= b["y"] < vh - 40), (round(b["y"]) if b else None)


def guarded(cids: tuple, fn, side: str) -> bool:
    """Run one part on one side. A part that stops fails every claim it feeds (its evidence so far is kept), and
    returns False so later parts that need its records do not run."""
    steps = len(w.data["steps"])
    try:
        fn(side)
        return True
    except Exception as e:
        traceback.print_exc()
        why = f"{side} walk stopped in {fn.__name__} after {len(w.data['steps']) - steps} screen(s): " \
              f"{type(e).__name__}: {str(e).splitlines()[0][:160]}"
        for cid in cids:
            w.status(cid, "failed", why)
        return False


# ---------------------------------------------------------------- DB scripts

PICK = r'''
import json, sys
import frappe
from nirmaan_stack.api.payments.payment_summary import get_payment_summary
from nirmaan_stack.api.payees.vendor_payee import get_vendor_account
from nirmaan_stack.api.payments.tds_forecast import forecast_work_order_tds
from nirmaan_stack.services import payment_tds

pe, admin, acc, amount = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
frappe.set_user(pe)
wos = frappe.get_list("Service Requests", filters={"status": "Approved"},
                      fields=["name", "vendor", "project", "gst", "service_category_list"], limit_page_length=0)
out = []
for wo in wos:
    if frappe.db.get_value("Projects", wo.project, "status") == "CEO Hold":
        continue
    waiting = frappe.db.count("Project Payments", {"document_type": "Service Requests", "document_name": wo.name,
                                                    "status": ["in", ["Requested", "CEO Pending", "Approved"]]})
    try:
        if not (get_vendor_account(wo.vendor) or {}).get("payee"):
            continue
        s = get_payment_summary("Service Requests", wo.name)
    except Exception:
        continue
    limit = s.get("limit") or {}
    caps = limit.get("caps") or {}
    v = frappe.db.get_value("Vendors", wo.vendor, ["vendor_name", "vendor_pan", "tds_deduction_percentage"], as_dict=True)
    pan = (v.vendor_pan or "").strip().upper()
    row = {"wo": wo.name, "vendor": wo.vendor, "vendor_name": v.vendor_name, "rate": payment_tds.vendor_rate(wo.vendor),
           "individual_pan": len(pan) >= 4 and pan[3] in "PH", "has_pan": bool(pan),
           "company_borne": payment_tds.is_company_borne("Service Requests", wo.name),
           "gst_on": bool(limit.get("gst_on")), "base_cap": (caps.get("base") or {}).get("cap", s.get("left") or 0),
           "gst_cap": (caps.get("gst") or {}).get("cap", 0), "passes": (limit.get("invoice_check") or {}).get("passes", True),
           "raised": (limit.get("invoice_check") or {}).get("raised", 0),
           "invoiced": (limit.get("invoice_check") or {}).get("invoiced", 0),
           "waiting": waiting}
    if row["base_cap"] >= 15000:
        f = forecast_work_order_tds(wo.name, amount if row["base_cap"] >= amount else 16000)
        row["forecast"] = f.get("forecast")
    out.append(row)
seen = {}
for role, user in (("pe", pe), ("admin", admin), ("acc", acc)):
    frappe.set_user(user)
    seen[role] = len(frappe.get_list("Service Requests", filters={"name": ["in", [r["wo"] for r in out]]},
                                     limit_page_length=0))
frappe.set_user(pe)
terms = frappe.db.sql("""
    SELECT t.parent, t.name, t.label, t.amount, po.vendor, po.status
    FROM "tabPO Payment Terms" t JOIN "tabProcurement Orders" po ON po.name = t.parent
    WHERE t.term_status = 'Created' AND COALESCE(t.payment_type, '') != 'Credit' AND t.amount BETWEEN 15000 AND 50000
      AND po.status = 'Delivered'
    ORDER BY t.amount DESC""", as_dict=True)
visible = set(frappe.get_list("Procurement Orders", filters={"name": ["in", [t.parent for t in terms] or [""]]},
                              pluck="name", limit_page_length=0))
po = None
for t in terms:
    if t.parent in visible and (get_vendor_account(t.vendor) or {}).get("payee"):
        if po is None:
            po = {"po": t.parent, "term": t.name, "label": t.label, "amount": t.amount}
        elif t.name != po["term"]:
            po["other_term"] = t.name
            break
print(json.dumps({"wos": out, "seen": seen, "of": len(out), "po": po}, default=str))
'''

# A payment request refused before anything is written (Rule 1 at the server; the PO-term endpoint and a WO
# cheque). frappe.db.commit is a no-op here and everything is rolled back, so the env keeps nothing either way.
REFUSE = r'''
import json, sys
import frappe
from frappe.utils import nowdate
frappe.db.commit = lambda *a, **k: None
kind, user, wo, amount, cheque = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]), float(sys.argv[5])
extra = json.loads(sys.argv[6]) if len(sys.argv) > 6 else {}
frappe.set_user(user)
cheque_no = "9" + frappe.generate_hash(length=8).translate(str.maketrans("abcdef", "123456"))[:8]
fields = {"mode_of_payment": "Cheque", "bank": "ICICI Bank", "cheque_no": cheque_no, "cheque_date": nowdate(),
          "cheque_amount": cheque, "cheque_attachment": "/private/files/walk-made-up-cheque.png"}
try:
    if kind == "wo":
        from nirmaan_stack.api.payments.project_payments import create_payment_request_for_service
        res = create_payment_request_for_service(json.dumps({"doctype": "Service Requests", "docname": wo,
                                                             "amount": amount, **fields}))
    else:
        from nirmaan_stack.api.payments.project_payments import create_project_payment
        v, p = frappe.db.get_value("Service Requests", wo, ["vendor", "project"])
        res = create_project_payment("Service Requests", wo, v, amount, p, extra["term"], **fields)
    answer = {"refused": False, "result": str(res)[:300]}
except Exception as e:
    answer = {"refused": True, "message": str(e)[:400]}
frappe.db.rollback()
print(json.dumps(answer))
'''

STATE = r'''
import json, sys
import frappe
out = {}
for wo in json.loads(sys.argv[1]):
    pays = frappe.get_all("Project Payments", filters={"document_type": "Service Requests", "document_name": wo},
                          fields=["name", "status", "amount", "mode_of_payment", "cheque", "cheque_no",
                                  "is_gst_payment", "creation"], order_by="creation asc")
    for p in pays:
        p["tds"] = frappe.get_all("Payment TDS Deduction", filters={"project_payment": p.name},
                                  fields=["gross_amount", "tds_amount", "tds_percentage", "borne_by"])
        p["cheque_status"] = frappe.db.get_value("Cheques", p.cheque, "status") if p.cheque else None
        p["cheque_number"] = frappe.db.get_value("Cheques", p.cheque, "cheque_no") if p.cheque else None
        p["comments"] = frappe.get_all("Comment", filters={"reference_doctype": "Project Payments",
                                       "reference_name": p.name, "comment_type": "Comment"}, pluck="content")
    out[wo] = pays
rows = {}
for no in json.loads(sys.argv[2]) if len(sys.argv) > 2 else []:
    rows[no] = frappe.get_all("Outflow Import Row", filters={"reference_id": no},
                              fields=["name", "row_status", "outcome_note"], order_by="creation desc", limit=1)
print(json.dumps({"wos": out, "rows": rows}, default=str))
'''

SET_RATE = r'''
import json, sys
import frappe
vendor, rate = sys.argv[1], sys.argv[2]
before = frappe.db.get_value("Vendors", vendor, "tds_deduction_percentage")
# Teardown on the throwaway env: no Vendors hook reads the rate (it is read at request and at approval only).
# A rate read as None goes back as 0: the column is NOT NULL (vendor_rate reads 0 as no rate).
frappe.db.set_value("Vendors", vendor, "tds_deduction_percentage", 0 if rate == "None" else float(rate),
                    update_modified=False)
frappe.db.commit()
print(json.dumps({"vendor": vendor, "was": before, "now": frappe.db.get_value("Vendors", vendor, "tds_deduction_percentage")}))
'''

# The cheque payments a record's Transaction Details leaves out (mode Cheque, not Paid / Rejected): what its
# "Cheque Pending" badge counts. Each with its cheque line's amount (the cheque written for that payment).
PENDING = r'''
import json, sys
import frappe
out = {}
for doctype, name in json.loads(sys.argv[1]):
    pays = frappe.get_all("Project Payments", filters={"document_type": doctype, "document_name": name,
                          "mode_of_payment": "Cheque", "status": ["not in", ["Paid", "Rejected"]]},
                          fields=["name", "status", "amount", "cheque", "cheque_no"], order_by="creation asc")
    for p in pays:
        p["line"] = frappe.db.get_value("Cheque Line", {"parent": p.cheque, "payment_name": p.name}, "amount") \
            if p.cheque else None
        if p.cheque and not p.cheque_no:
            p.cheque_no = frappe.db.get_value("Cheques", p.cheque, "cheque_no")
    out[name] = pays
print(json.dumps(out, default=str))
'''

GST_FORECAST = r'''
import json, sys
import frappe
from nirmaan_stack.api.payments.tds_forecast import forecast_work_order_tds
frappe.set_user(sys.argv[1])
print(json.dumps({"forecast": forecast_work_order_tds(sys.argv[2], float(sys.argv[3]), 1, float(sys.argv[3]))}, default=str))
'''


# ---------------------------------------------------------------- picking

state: dict = {"before": {}, "after": {}}


def pick(side: str) -> None:
    task = ENVS[side]
    st = state[side]
    st["users"] = u = users(task)
    facts = py(task, f"pick-{side}", PICK, u[PE], u[ADMIN], u[ACC], str(AMOUNT))
    st["facts"] = facts
    wos = facts["wos"]
    w.check("c1", "Admin, Accountant", f"{side}: the Admin and the Accountant see every candidate Work Order (the "
            "candidates are the Procurement Executive's own get_list; get_list as each)",
            json.dumps(facts["seen"]) + f" of {facts['of']}",
            facts["seen"]["admin"] == facts["of"] and facts["seen"]["acc"] == facts["of"], kind="must")

    def units(r) -> int:
        """How many requests of AMOUNT the Procurement Executive can still raise on r: its base cap, and the invoice
        check (a request waits once money raised exceeds approved invoices by ₹100 or more)."""
        if not (r["passes"] and r["waiting"] == 0 and r.get("forecast")):
            return 0
        room = r["invoiced"] + 100 - r["raised"]
        by_invoice = max(1, -(-room // AMOUNT)) if room > 0 else 0
        return int(min(r["base_cap"] // AMOUNT, by_invoice))
    left = {r["wo"]: units(r) for r in wos}
    normal = [r for r in wos if r["rate"] and not r["company_borne"] and left[r["wo"]]]
    normal.sort(key=lambda r: -left[r["wo"]])
    edited: set = set()
    slots: dict = {}

    def take(name, pool, need=1, cond=lambda r: True):
        for r in pool:
            if left[r["wo"]] >= need and r["vendor"] not in edited and cond(r):
                left[r["wo"]] -= need
                slots[name] = r
                return r
        raise RuntimeError(f"{side}: no Work Order left for slot {name}")

    def editable(r):
        return r["has_pan"] and not r["individual_pan"]
    if side == "after":
        # C (cheque) and I (Online) on one vendor, so one Edit Vendor changes the rate under both
        by_vendor: dict = {}
        for r in normal:
            if editable(r):
                by_vendor.setdefault(r["vendor"], 0)
                by_vendor[r["vendor"]] += left[r["wo"]]
        vendor = next((v for v, n in sorted(by_vendor.items(), key=lambda x: -x[1]) if n >= 2), None)
        if vendor is None:
            raise RuntimeError(f"{side}: no vendor with an editable rate has room for two requests")
        take("C", normal, cond=lambda r: r["vendor"] == vendor)
        take("I", normal, cond=lambda r: r["vendor"] == vendor)
        edited.add(vendor)
        no_rate = [r for r in wos if not r["rate"] and not r["company_borne"] and editable(r)
                   and r["base_cap"] >= 16000 and r["passes"] and r["waiting"] == 0]
        if no_rate:
            slots["D"] = dict(no_rate[0], made=False)
        else:   # set up: Edit Vendor puts the rate at 0 before the request (Q2's "no rate at the request")
            take("D", normal, cond=editable)
            slots["D"] = dict(slots["D"], made=True)
        edited.add(slots["D"]["vendor"])
        for name in ("A", "B", "E", "H"):
            take(name, normal)
        take("F", normal, need=2)
        g = [r for r in wos if r["rate"] and not r["company_borne"] and r["base_cap"] >= AMOUNT and r.get("forecast")
             and r["vendor"] not in edited and r["wo"] not in {x["wo"] for x in slots.values()}]
        if not g:
            raise RuntimeError(f"{side}: no Work Order left for slot G")
        slots["G"] = sorted(g, key=lambda r: r["rate"] != 2)[0]
        misc = [r for r in wos if r["rate"] and r["company_borne"] and left[r["wo"]]]
        if misc:
            take("M", misc)
        gst = [r for r in wos if r["gst_on"] and r["gst_cap"] > 0 and r["passes"]]
        if gst:
            slots["GST"] = gst[0]
    else:
        take("I", normal, cond=editable)
        edited.add(slots["I"]["vendor"])
        take("A", normal)
    st["slots"] = slots
    st["po"] = facts["po"]
    (out / f"slots-{side}.json").write_text(json.dumps(slots, indent=1, default=str))
    print(side, {k: (v["wo"], v["vendor"], v["rate"]) for k, v in slots.items()}, facts["po"])


def fc(side: str, slot: str) -> dict:
    """The server's forecast for the slot's request (TDS on the request at the vendor's rate, who bears it)."""
    return state[side]["slots"][slot]["forecast"]


def db_state(side: str, *wos: str, cheques=()) -> dict:
    return py(ENVS[side], "state", STATE, json.dumps(list(wos)), json.dumps(list(cheques)))


def pending(side: str, doctype: str, name: str) -> list:
    return py(ENVS[side], "pending", PENDING, json.dumps([[doctype, name]]))[name]


def cheque_amount(p: dict) -> float:
    return float(p["line"] if p.get("line") is not None else p["amount"])


def payment(side: str, wo: str, **match) -> dict:
    """The newest payment of `wo` matching every field in `match` (e.g. its cheque_number), or {}."""
    pays = db_state(side, wo)["wos"][wo]
    return next((p for p in reversed(pays) if all(p.get(k) == v for k, v in match.items())), {})


# ---------------------------------------------------------------- the Procurement Executive's requests

def pe_after(side: str) -> None:
    st = state[side]
    u = st["users"][PE]
    s = st["slots"]
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        page.route(PHOTO_READ, lambda r: r.fulfill(json={"message": {}}))   # the env has no AI key: typed by hand

        # A: c1, c12, c2 and c9
        f = fc(side, "A")
        net = f["vendor_gets"]
        wo = s["A"]["wo"]
        open_wo(page, "c1", side, PE, u, wo, " (vendor rate " + pct(f["rate"]) + "%)")
        card = cheques_card(page)
        wstep(page, "c9", side, PE, u, f"The cheques card is \"{card_title(page)}\".",
               pins=[pin(card, "the cheques card", "info")])
        dlg = request_dialog(page, "c1", side, PE, u, wo, f"{wo}: Request Payment.")
        fail = {"on": True}

        def forecast(route):
            if fail["on"]:
                route.fulfill(status=500, json={"exc_type": "WalkForcedFailure", "message": "made-up failure"})
            else:
                route.continue_()
        page.route(FORECAST, forecast)
        type_amount(page, dlg, AMOUNT)
        modes = dlg.locator("label[for=pay-mode-online], label[for=pay-mode-cheque]")
        w.check("c1", PE, "Mode of Payment offers Online and Cheque", f"{modes.count()} radios", modes.count() == 2)
        wstep(page, "c1", side, PE, u, f"Custom {rs(AMOUNT, False)}. Mode of Payment offers Online and Cheque. "
              "(From here the walk makes the browser's TDS forecast call fail, for G5.) Choose Cheque.",
              click=mode_cheque(dlg), pins=[pin(dlg.get_by_text("Mode of Payment", exact=True), "Online / Cheque",
                                                "info")])
        settle(page)
        msg = dlg.get_by_text(re.compile(r"^The TDS could not be worked out"))
        seen = msg.count() > 0
        w.check("c12", PE, "the forecast failing shows \"The TDS could not be worked out…\" with Retry",
                msg.first.inner_text().strip() if seen else "no message", seen)
        w.check("c12", PE, "Confirm stays disabled while the forecast failed", str(confirm(dlg).is_disabled()),
                confirm(dlg).is_disabled())
        retry = dlg.get_by_role("button", name="Retry")
        wstep(page, "c12", side, PE, u, "G5: the forecast call fails (500). The Cheque section says the TDS could not be "
              "worked out and Request stays disabled; no cheque figure. Retry while it still fails.",
              click=retry, pins=[pin(msg, "the G5 message and Retry", "info")])
        settle(page)
        w.check("c12", PE, "Retry while the call still fails: the message stays, no cheque figure",
                f"message {msg.count() > 0}, box {box(dlg).count() > 0}", msg.count() > 0 and box(dlg).count() == 0)
        fail["on"] = False
        if retry.count() and retry.first.is_visible():
            wstep(page, "c12", side, PE, u, "Still failing: the message stays. The walk lets the call through. Retry.",
                  click=retry, settle_ms=100)
        else:
            w.check("c12", PE, "the walk let the call through and clicked Retry", "the data hook asked again by "
                    "itself first, so Retry was gone before the click", True, kind="info")
        settle(page)
        bx = box(dlg)
        bx.wait_for(timeout=20_000)
        bx_text = bx.inner_text()
        want = f"Write the cheque for {rs(net)}"
        w.check("c12", PE, "Retry brings the cheque box back", bx_text.splitlines()[0] if bx_text else "", want in bx_text.replace("\n", " "))
        w.check("c1", PE, f"the box says \"{want}\" and how it is made up ({rs(AMOUNT)} requested − {rs(f['tds'])} TDS "
                f"({pct(f['rate'])}%))", " / ".join(bx_text.splitlines()),
                want in bx_text.replace("\n", " ") and f"{rs(AMOUNT)} requested − {rs(f['tds'])} TDS ({pct(f['rate'])}%)" in bx_text)
        above = bx.bounding_box()["y"] < dlg.get_by_text("Cheque photo").first.bounding_box()["y"]
        w.check("c1", PE, "the box sits above the cheque photo", str(above), above)
        wstep(page, "c1", side, PE, u, f"The cheque box is back: \"{want}\", {rs(AMOUNT)} requested less the TDS "
               "withheld at approval, above the photo.",
               pins=[pin(bx, "Write the cheque for, above the photo", "info")])
        no = cheque_no()
        wrong = round(net - 3)
        fill_cheque(page, dlg, wrong, no)
        h = hint(dlg)
        text = h.inner_text() if h.count() else ""
        w.check("c2", PE, f"{rs(wrong)} (₹3 off) reads \"Must be {rs(net)}\"", text, text == f"Must be {rs(net)}")
        w.check("c2", PE, "Confirm is disabled while it is off", str(confirm(dlg).is_disabled()), confirm(dlg).is_disabled())
        wstep(page, "c2", side, PE, u, f"Photo uploaded (the env cannot read it: typed by hand). Cheque {no} for "
               f"{rs(wrong)}, ₹3 short: the field says \"{text}\", Confirm is disabled.",
               pins=[pin(h, text, "info"), pin(confirm(dlg), "Confirm disabled", "info")])
        near = round(net + 2, 2)
        dlg.locator("#cheque-amount").fill(str(near))
        settle(page, 1200)
        text2 = hint(dlg).inner_text() if hint(dlg).count() else ""
        w.check("c2", PE, f"{rs(near)} (₹2 over) reads Matches", text2, text2 == "Matches")
        dlg.locator("#cheque-amount").fill(str(net))
        settle(page, 1200)
        text3 = hint(dlg).inner_text() if hint(dlg).count() else ""
        w.check("c2", PE, f"{rs(net)} reads Matches and Confirm is enabled", f"{text3}, disabled={confirm(dlg).is_disabled()}",
                text3 == "Matches" and not confirm(dlg).is_disabled())
        submit(page, dlg, "c2", side, PE, u, f"{rs(near)} (₹2 over) read \"{text2}\"; written for {rs(net)} it reads "
               f"\"{text3}\". Confirm.", pins=[pin(hint(dlg), text3, "info")])
        st.setdefault("cheques", {})["A"] = no
        # c9: the page, no reload
        card = cheques_card(page)
        crow = page.get_by_role("row").filter(has_text=no).filter(has_text="Payment cheque")
        try:
            crow.first.wait_for(timeout=15_000)
            shown = True
        except Exception:
            shown = False
        w.check("c9", PE, f"the cheques card shows cheque {no} right after the request, without a reload", str(shown), shown)
        wstep(page, "c9", side, PE, u, f"No reload: the cheques card lists cheque {no}, Approval Pending.",
               pins=[pin(crow if shown else card, f"cheque {no}" if shown else "cheque missing", "info" if shown else "must")])
        txn_shown(page, "c9", PE)
        trow = txn_row(page, f"Cheque {no}")
        listed = trow.count() > 0
        w.check("c9", PE, "Transaction Details does NOT list the waiting cheque payment (the PO rule)",
                trow.first.inner_text().replace("\n", " ")[:160] if listed else "no row", not listed)
        pend = pending(side, "Service Requests", wo)
        want = hover_want("c9", PE, pend, no)
        badge_step(page, "c9", side, PE, u, f"Transaction Details: no row for the waiting payment; its header shows "
                   f"\"Cheque Pending {len(pend)}\". Hover: \"{want}\" (the cheque, {rr(net)} written).", len(pend),
                   wants=[want])
        if listed:
            wstep(page, "c9", side, PE, u, "The waiting cheque payment is still listed.",
                  pins=[pin(trow, "listed, though not Paid / Rejected", "must")])

        # B: c3, the Company choice, 1 rupee short
        f = fc(side, "B")
        wo = s["B"]["wo"]
        open_wo(page, "c3", side, PE, u, wo)
        dlg = request_dialog(page, "c3", side, PE, u, wo, f"{wo}: Request Payment.")
        type_amount(page, dlg, AMOUNT)
        mode_cheque(dlg).click()
        bx = box(dlg)
        bx.wait_for(timeout=20_000)
        choice = dlg.locator("label[for=cheque-tds-company]")
        w.check("c3", PE, "the box offers TDS borne by Vendor / Company", str(choice.count()), choice.count() == 1)
        wstep(page, "c3", side, PE, u, f"Cheque mode on {wo} (vendor rate {pct(f['rate'])}%): \"TDS {rs(f['tds'])} "
               f"({pct(f['rate'])}%) borne by Vendor / Company\", Vendor first. Choose Company.", click=choice,
               pins=[pin(bx, "the Vendor / Company choice", "info")])
        settle(page)
        bx_text = box(dlg).inner_text().replace("\n", " ")
        w.check("c3", PE, f"Company: \"Write the cheque for {rs(AMOUNT)}\", the company pays the TDS on top",
                bx_text, f"Write the cheque for {rs(AMOUNT)}" in bx_text and "company pays" in bx_text)
        no = cheque_no()
        fill_cheque(page, dlg, AMOUNT - 1, no)
        text = hint(dlg).inner_text() if hint(dlg).count() else ""
        w.check("c3", PE, f"{rs(AMOUNT - 1)} (₹1 short of the whole amount) reads \"Must be {rs(AMOUNT)}\", Confirm "
                "disabled", f"{text}, disabled={confirm(dlg).is_disabled()}",
                text == f"Must be {rs(AMOUNT)}" and confirm(dlg).is_disabled())
        wstep(page, "c3", side, PE, u, f"Company: the box says write it for the whole {rs(AMOUNT)}. A cheque of "
               f"{rs(AMOUNT - 1)}: \"{text}\", Confirm disabled.",
               pins=[pin(box(dlg), "the whole amount", "info"), pin(hint(dlg), text, "info")])
        dlg.locator("#cheque-amount").fill(str(AMOUNT))
        settle(page, 1200)
        text = hint(dlg).inner_text() if hint(dlg).count() else ""
        submit(page, dlg, "c3", side, PE, u, f"{rs(AMOUNT)}: \"{text}\". Confirm.", pins=[pin(hint(dlg), text, "info")])
        st["cheques"]["B"] = no
        p = payment(side, wo, cheque_number=no)
        note = next((c for c in p.get("comments", []) if "borne by the company" in c), "")
        w.check("c3", PE, "the payment's timeline says the company bears the TDS (DB: its Comment; the app shows no "
                "payment timeline, the Desk form does)", note or "; ".join(p.get("comments", [])), bool(note))
        w.check("c3", PE, f"DB: the payment is Requested at {rs(AMOUNT)} on a {rs(AMOUNT)} cheque",
                f"{p.get('status')} {p.get('amount')}", p.get("status") == "Requested" and p.get("amount") == AMOUNT)

        # C (Q1), E (G1), F (G3), H (bulk): vendor cheques, quick
        for slot, cid in (("C", "c7"), ("E", "c10"), ("F", "c11"), ("H", "c17")):
            f = fc(side, slot)
            wo = s[slot]["wo"]
            open_wo(page, cid, side, PE, u, wo, f" (vendor rate {pct(f['rate'])}%)")
            dlg = request_dialog(page, cid, side, PE, u, wo, f"{wo}: Request Payment.")
            type_amount(page, dlg, AMOUNT)
            mode_cheque(dlg).click()
            box(dlg).wait_for(timeout=20_000)
            no = cheque_no()
            fill_cheque(page, dlg, f["vendor_gets"], no)
            submit(page, dlg, cid, side, PE, u, f"{rs(AMOUNT, False)} by Cheque {no} for {rs(f['vendor_gets'])} "
                   f"({rs(f['tds'])} TDS at {pct(f['rate'])}%). Confirm.", pins=[pin(box(dlg), "the cheque box", "info")])
            st["cheques"][slot] = no
            if slot == "C":
                pend = pending(side, "Service Requests", wo)
                st["c7_want"] = hover_want("c7", PE, pend, no)
                badge_step(page, "c7", side, PE, u, f"{wo} at the request: its waiting row is hidden; the badge's "
                           f"hover reads cheque {no} at {rr(f['vendor_gets'])} ({rs(f['tds'], False)} TDS at "
                           f"{pct(f['rate'])}% off {rs(AMOUNT, False)}).", len(pend), wants=[st["c7_want"]])

        # D (Q2): no rate at the request
        if "D" in s:
            wo = s["D"]["wo"]
            amt = AMOUNT if s["D"]["base_cap"] >= AMOUNT else 16_000
            st["d_amount"] = amt
            open_wo(page, "c8", side, PE, u, wo, " (its vendor has no TDS rate)")
            dlg = request_dialog(page, "c8", side, PE, u, wo, f"{wo}: Request Payment.")
            type_amount(page, dlg, amt)
            mode_cheque(dlg).click()
            bx = box(dlg)
            bx.wait_for(timeout=20_000)
            bx_text = bx.inner_text().replace("\n", " ")
            w.check("c8", PE, f"no rate: \"Write the cheque for {rs(amt)}\", the whole amount, no choice",
                    bx_text, f"Write the cheque for {rs(amt)}" in bx_text and "The whole amount requested" in bx_text
                    and not dlg.locator("label[for=cheque-tds-company]").count())
            no = cheque_no()
            fill_cheque(page, dlg, amt, no)
            submit(page, dlg, "c8", side, PE, u, f"The vendor has no rate: the box says the whole amount "
                   f"({rs(amt)}) and offers no choice. Cheque {no} for {rs(amt)}. Confirm.",
                   pins=[pin(box(dlg), "the whole amount, no rate", "info")])
            st["cheques"]["D"] = no

        # M (c6): Misc / Transport only
        if "M" in s:
            f = fc(side, "M")
            wo = s["M"]["wo"]
            open_wo(page, "c6", side, PE, u, wo, " (Misc / Transport only)")
            dlg = request_dialog(page, "c6", side, PE, u, wo, f"{wo}: Request Payment.")
            type_amount(page, dlg, AMOUNT)
            mode_cheque(dlg).click()
            bx = box(dlg)
            bx.wait_for(timeout=20_000)
            bx_text = bx.inner_text().replace("\n", " ")
            ok = (f"Write the cheque for {rs(AMOUNT)}" in bx_text and "company pays" in bx_text
                  and not dlg.locator("label[for=cheque-tds-company]").count())
            w.check("c6", PE, f"the whole {rs(AMOUNT)}, the company pays the {rs(f['tds'])} TDS on top, no choice",
                    bx_text, ok)
            no = cheque_no()
            fill_cheque(page, dlg, AMOUNT, no)
            submit(page, dlg, "c6", side, PE, u, f"Misc / Transport only: the whole amount, the company pays the TDS on "
                   f"top, no Vendor / Company choice. Cheque {no} for {rs(AMOUNT)}. Confirm.",
                   pins=[pin(box(dlg), "whole amount, Company, no choice", "info")])
            st["cheques"]["M"] = no

        # I (c15): Online, its TDS line
        online_request(page, side, u, "I")

        # GST (c16): the dialog with GST chosen
        if "GST" in s:
            wo = s["GST"]["wo"]
            open_wo(page, "c16", side, PE, u, wo, " (GST on, GST left to pay)")
            dlg = request_dialog(page, "c16", side, PE, u, wo, f"{wo}: Request Payment.")
            gst = dlg.get_by_text("GST", exact=True).first
            wstep(page, "c16", side, PE, u, "Pay for: choose GST.", click=gst)
            settle(page)
            mode = dlg.get_by_text("Mode of Payment")
            w.check("c16", PE, "a GST payment shows no Mode of Payment: it goes to the Accountant as a GST request, "
                    "Online", f"Mode of Payment shown: {mode.count() > 0}", mode.count() == 0, kind="info")
            wstep(page, "c16", side, PE, u, "GST chosen: no Mode of Payment; it is sent to the Accountant (Online). "
                   "A GST cheque is reachable only by the Administrator system account's own request.",
                   pins=[pin(dlg.get_by_role("button", name="Send to Accountant"), "no cheque for a GST payment here",
                             "info")])
            dlg.get_by_role("button", name="Cancel").click()


def online_request(page, side, u, slot):
    st = state[side]
    f = fc(side, slot)
    wo = st["slots"][slot]["wo"]
    open_wo(page, "c15", side, PE, u, wo, f" (vendor rate {pct(f['rate'])}%)")
    dlg = request_dialog(page, "c15", side, PE, u, wo, f"{wo}: Request Payment.")
    type_amount(page, dlg, AMOUNT)
    line = dlg.get_by_text(re.compile(r"^TDS \d"))
    text = line.first.inner_text() if line.count() else ""
    want = f"TDS {pct(f['rate'])}%: {rs(f['tds'])} · Vendor gets {rs(f['vendor_gets'])}"
    st["online_line"] = text
    w.check("c15", PE, f"the Online TDS line reads \"{want}\"", text, text == want)
    modes = dlg.get_by_text("Mode of Payment").locator("xpath=..").inner_text().replace("\n", " ")
    modes = modes.replace("Mode of Payment", "").strip()
    st["online_modes"] = modes
    submit(page, dlg, "c15", side, PE, u, f"Online, {rs(AMOUNT, False)}: \"{text}\". Mode of Payment: {modes}. Confirm.",
           pins=[pin(line, text, "info"), pin(dlg.get_by_text("Mode of Payment").locator("xpath=.."),
                                              "before: Online only" if side == "before" else "Online chosen",
                                              "info")])


def pe_before(side: str) -> None:
    st = state[side]
    u = st["users"][PE]
    s = st["slots"]
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        wo = s["A"]["wo"]
        open_wo(page, "c1", side, PE, u, wo)
        dlg = request_dialog(page, "c1", side, PE, u, wo, f"{wo}: Request Payment.")
        type_amount(page, dlg, AMOUNT)
        block = dlg.get_by_text("Mode of Payment", exact=True).locator("xpath=..")
        text = block.inner_text().replace("\n", " ")
        w.check("c1", PE, "before: Mode of Payment is Online, not a choice", text,
                dlg.locator("#pay-mode-cheque").count() == 0, kind="info")
        wstep(page, "c1", side, PE, u, f"Before: Request Payment on a Work Order shows \"{text}\": no Cheque.",
               pins=[pin(block, "Online only", "info")])
        dlg.get_by_role("button", name="Cancel").click()
        online_request(page, side, u, "I")
        trow = online_row(page, rs(AMOUNT, False), "Requested")
        wstep(page, "c9", side, PE, u, "Before: Transaction Details lists the Online request.",
               pins=[pin(trow, "Online request", "info")])
        no_badge(page, "c18", side, PE, u, "Before: the Transaction Details header has no Cheque Pending badge.")
        title = card_title(page)
        w.check("c9", PE, "before: the Work Order's cheques card title", title, True, kind="info")
        wstep(page, "c9", side, PE, u, f"Before: the cheques card is \"{title}\" (Security Deposit cheques only).",
               pins=[pin(cheques_card(page), title, "info")])


def card_title(page) -> str:
    t = page.get_by_text(re.compile(r"^(Cheques issued for|Security Deposits for) this WO$"))
    return t.first.inner_text() if t.count() else ""


# ---------------------------------------------------------------- the Admin

def edit_rate(page, side, cid, user, slot, rate):
    """Work Orders › All WO › the slot's row › its vendor › Edit Vendor Details: TDS % to `rate`, Update."""
    st = state[side]
    r = st["slots"][slot]
    link = find_in_list(page, "Work Orders", "WO ID", r["wo"], "/service-requests/")
    vlink = page.get_by_role("row").filter(has=link).locator(f"a[href='/vendors/{r['vendor']}']").first
    wstep(page, cid, side, ADMIN, user, f"Work Orders › All WO › {r['wo']}: open its vendor.", click=vlink)
    settle(page, 2500)
    wstep(page, cid, side, ADMIN, user, "The vendor's page. Edit Vendor Details.",
           click=page.get_by_role("button", name="Edit Vendor Details"))
    field = page.get_by_role("spinbutton", name=re.compile(r"^TDS Deduction Percentage"))
    field.wait_for(timeout=20_000)
    old = field.input_value()
    st.setdefault("rates", {}).setdefault(r["vendor"], st["slots"][slot]["rate"])   # for restore(), before any save
    field.fill(str(rate))
    settle(page, 800)
    upd = page.get_by_role("button", name="Update", exact=True)
    wstep(page, cid, side, ADMIN, user, f"TDS Deduction Percentage {old}% → {rate}%. Update.", click=upd,
           pins=[pin(field, f"{old}% → {rate}%", "info")])
    page.wait_for_timeout(3000)
    now = py(ENVS[side], "rate", "import json,sys,frappe\nprint(json.dumps({'rate': frappe.db.get_value('Vendors', "
                                 "sys.argv[1], 'tds_deduction_percentage')}))\n", r["vendor"])["rate"]
    w.check(cid, ADMIN, f"DB: the vendor's rate is now {rate}%", f"{now}", float(now or 0) == float(rate))
    r["rate_now"] = rate
    if float(now or 0) != float(rate):
        page.screenshot(path=str(out / f"edit-vendor-{side}-{slot}.png"))
        py(ENVS[side], "set-rate", SET_RATE, r["vendor"], str(rate))
        w.check(cid, ADMIN, "Edit Vendor's Update did not save: the walk set the rate with a DB write instead",
                "set by DB", False, kind="should")
    page.keyboard.press("Escape")


def approve_row(page, side, cid, user, wo, label, pins_fn=None, cheque=None):
    """Project Payment & Expense › Payment Pending Approval › the Work Order's row › Approve; the dialog's Approve."""
    sidebar(page, "Project Payment & Expense")
    page.get_by_role("button", name=re.compile(r"^Payment Pending Approval")).first.click()
    settle(page, 2500)
    search = page.get_by_role("textbox", name=re.compile(r"^Search PO, SR"))
    if search.count():
        search.fill(wo)
        settle(page, 2000)
    row = page.get_by_role("row").filter(has_text=wo).filter(has=page.get_by_role("button", name="Approve"))
    row = row.filter(has_text=f"Cheque {cheque}") if cheque else row.filter(has_not_text="Cheque")
    row.first.wait_for(timeout=30_000)
    wstep(page, cid, side, ADMIN, user, f"Project Payment & Expense › Payment Pending Approval: {wo}'s {label}. "
           "Approve.", click=row.first.get_by_role("button", name="Approve"))
    dlg = page.get_by_role("dialog").or_(page.get_by_role("alertdialog")).last
    dlg.wait_for()
    settle(page, 2500)
    text = dlg.inner_text()
    pins = pins_fn(dlg) if pins_fn else []
    btn = dlg.get_by_role("button", name=re.compile(r"^(Approve|Confirm approve)")).last
    wstep(page, cid, side, ADMIN, user, f"The approve dialog. {btn.inner_text().strip()}.", click=btn, pins=pins)
    dlg.wait_for(state="hidden", timeout=30_000)
    settle(page)
    return text


def tds_line(dlg):
    return dlg.get_by_text(re.compile(r"requested · .* TDS"))


def admin_after(side: str) -> None:
    st = state[side]
    u = st["users"][ADMIN]
    s = st["slots"]
    task = ENVS[side]
    with session(task, u, a.password) as (page, _):
        tall(page)
        page.route(PHOTO_READ, lambda r: r.fulfill(json={"message": {}}))
        # c7 / c15: one rate edit on C's vendor (I shares it when the data had a pair)
        old = s["C"]["rate"]
        new = 1 if old != 1 else 2
        st["new_rate"] = new
        edit_rate(page, side, "c7", u, "C", new)
        if "D" in s:
            edit_rate(page, side, "c8", u, "D", 2)

        # c7: the waiting row after the edit
        f = fc(side, "C")
        wo = s["C"]["wo"]
        open_wo(page, "c7", side, ADMIN, u, wo, f" after the vendor's rate went {pct(old)}% → {new}%")
        pend = pending(side, "Service Requests", wo)
        at_new = rr(AMOUNT - round(AMOUNT * new / 100, 2))
        text = badge_step(page, "c7", side, ADMIN, u, f"After the rate edit the waiting row is still hidden; the "
                          f"badge's hover still reads cheque {st['cheques']['C']} at the request-day "
                          f"{rr(f['vendor_gets'])} ({pct(old)}%), not {at_new} ({new}%).", len(pend),
                          wants=[st["c7_want"]])
        line = next((ln for ln in text.splitlines() if st["cheques"]["C"] in ln), "")
        w.check("c7", ADMIN, f"the hover's line for cheque {st['cheques']['C']} does not move to the new rate "
                f"({at_new} at {new}%)", line or "no line", bool(line) and at_new not in line)
        text = approve_row(page, side, "c7", u, wo, f"cheque {st['cheques']['C']}",
                           lambda d: [pin(tds_line(d), "TDS line at approval", "info")], cheque=st["cheques"]["C"])
        want = f"{rs(AMOUNT, False)} requested · {rs(f['tds'], False)} TDS ({pct(f['rate'])}%) is withheld on approval"
        w.check("c7", ADMIN, f"the approve dialog says \"{want}\"", _line(text), want in text)
        p = payment(side, wo, cheque_number=st["cheques"]["C"])
        t = (p.get("tds") or [{}])[0]
        w.check("c7", ADMIN, f"DB: approval recorded {rs(f['tds'])} at {pct(f['rate'])}% Vendor (request-day), payment "
                f"{rs(f['vendor_gets'])}", f"{t} {p.get('amount')} {p.get('status')}",
                t.get("tds_amount") == f["tds"] and t.get("borne_by") == "Vendor" and p.get("amount") == f["vendor_gets"])

        # c15: Online on I, the approval-day rate
        online_approve(page, side, u, new)

        # c4: A
        f = fc(side, "A")
        wo = s["A"]["wo"]
        text = approve_row(page, side, "c4", u, wo, f"cheque {st['cheques']['A']}",
                           lambda d: [pin(tds_line(d), "withheld on approval", "info")], cheque=st["cheques"]["A"])
        want = f"{rs(AMOUNT, False)} requested · {rs(f['tds'], False)} TDS ({pct(f['rate'])}%) is withheld on approval"
        w.check("c4", ADMIN, f"the approve dialog says \"{want}\"", _line(text), want in text)
        p = payment(side, wo, cheque_number=st["cheques"]["A"])
        t = (p.get("tds") or [{}])[0]
        w.check("c4", ADMIN, f"DB: {rs(f['tds'])} Borne By Vendor; the payment is the cheque ({rs(f['vendor_gets'])}), "
                "Reconciliation Pending; the cheque Issued",
                f"tds {t.get('tds_amount')} {t.get('borne_by')}; payment {p.get('amount')} {p.get('status')}; cheque "
                f"{p.get('cheque_status')}",
                t.get("tds_amount") == f["tds"] and t.get("borne_by") == "Vendor" and p.get("amount") == f["vendor_gets"]
                and p.get("status") == "Reconciliation Pending" and p.get("cheque_status") == "Issued")

        # c5: B, Company
        f = fc(side, "B")
        wo = s["B"]["wo"]
        text = approve_row(page, side, "c5", u, wo, f"cheque {st['cheques']['B']} (Company chosen)",
                           lambda d: [pin(tds_line(d), "paid by the company on top", "info")], cheque=st["cheques"]["B"])
        want = f"{rs(AMOUNT, False)} requested · {rs(f['tds'], False)} TDS ({pct(f['rate'])}%) is paid by the company on top"
        w.check("c5", ADMIN, f"the approve dialog says \"{want}\"", _line(text), want in text)
        p = payment(side, wo, cheque_number=st["cheques"]["B"])
        t = (p.get("tds") or [{}])[0]
        w.check("c5", ADMIN, f"DB: the payment stays whole ({rs(AMOUNT)}), its row {rs(f['tds'])} Borne By Company",
                f"payment {p.get('amount')} {p.get('status')}; tds {t.get('tds_amount')} {t.get('borne_by')}",
                p.get("amount") == AMOUNT and t.get("borne_by") == "Company" and t.get("tds_amount") == f["tds"])
        open_wo(page, "c5", side, ADMIN, u, wo)
        nb = st["cheques"]["B"]
        txn_shown(page, "c5", ADMIN)
        trow = txn_row(page, f"Cheque {nb}")
        w.check("c5", ADMIN, f"the approved ({p.get('status')}) cheque payment is NOT listed in Transaction Details",
                f"{trow.count()} rows with its chip", trow.count() == 0)
        pend = pending(side, "Service Requests", wo)
        badge_step(page, "c5", side, ADMIN, u, f"Approved, {p.get('status')}: no row in Transaction Details; the "
                   f"badge's hover lists cheque {nb} at the whole {rr(AMOUNT)}.", len(pend),
                   wants=[hover_want("c5", ADMIN, pend, nb)])
        crow = cheques_card(page).get_by_role("row").filter(has_text=nb)
        bears = page.get_by_role("row").filter(has_text=nb).get_by_role("button", name="Company Bears TDS").count()
        w.check("c5", ADMIN, f"the cheques card lists cheque {nb}", f"{crow.count()} rows", crow.count() > 0)
        w.check("c5", ADMIN, f"Company Bears TDS is offered nowhere for it (no row naming cheque {nb} has the button)",
                f"{bears} buttons", bears == 0)
        if crow.count():
            wstep(page, "c5", side, ADMIN, u, f"The cheques card lists cheque {nb}; no Company Bears TDS for it "
                  "anywhere on the page.", pins=[pin(crow, f"cheque {nb}, no Company Bears TDS", "info")])
        else:
            wstep(page, "c5", side, ADMIN, u, f"The cheques card does not list cheque {nb}.",
                  pins=[pin(cheques_card(page), "cheque missing", "must")])

        # c8: D, a rate set before approval
        if "D" in s:
            wo = s["D"]["wo"]
            amt = st["d_amount"]
            text = approve_row(page, side, "c8", u, wo, f"cheque {st['cheques']['D']} (no rate at the request)",
                               lambda d: [pin(tds_line(d), "TDS line", "info")] if tds_line(d).count() else [],
                               cheque=st["cheques"]["D"])
            p = payment(side, wo, cheque_number=st["cheques"]["D"])
            t = (p.get("tds") or [{}])[0]
            w.check("c8", ADMIN, f"DB: the payment stays whole ({rs(amt)}), the TDS row is Company at the 2% set "
                    "before approval", f"payment {p.get('amount')}; tds {t}",
                    p.get("amount") == amt and t.get("borne_by") == "Company" and float(t.get("tds_percentage") or 0) == 2)
            w.check("c8", ADMIN, "the approve dialog's line", _line(text) or "no TDS line", True, kind="info")

        # c6: M
        if "M" in s:
            f = fc(side, "M")
            wo = s["M"]["wo"]
            text = approve_row(page, side, "c6", u, wo, f"cheque {st['cheques']['M']} (Misc / Transport)",
                               lambda d: [pin(tds_line(d), "company on top", "info")], cheque=st["cheques"]["M"])
            p = payment(side, wo, cheque_number=st["cheques"]["M"])
            t = (p.get("tds") or [{}])[0]
            w.check("c6", ADMIN, f"DB: whole {rs(AMOUNT)}, {rs(f['tds'])} Borne By Company",
                    f"payment {p.get('amount')}; tds {t.get('tds_amount')} {t.get('borne_by')}",
                    p.get("amount") == AMOUNT and t.get("borne_by") == "Company" and t.get("tds_amount") == f["tds"])

        # c17: H by bulk approve
        f = fc(side, "H")
        wo = s["H"]["wo"]
        sidebar(page, "Project Payment & Expense")
        page.get_by_role("button", name=re.compile(r"^Payment Pending Approval")).first.click()
        settle(page, 2500)
        page.get_by_role("textbox", name=re.compile(r"^Search PO, SR")).fill(wo)
        settle(page, 2000)
        row = page.get_by_role("row").filter(has_text=wo).filter(has_text=f"Cheque {st['cheques']['H']}")
        row.first.get_by_role("checkbox").click()
        settle(page, 800)
        bulk = page.get_by_role("button", name="Approve", exact=True).first
        wstep(page, "c17", side, ADMIN, u, f"Payment Pending Approval: tick {wo}'s cheque payment. The toolbar's "
               "Approve.", click=bulk, pins=[pin(row, "ticked", "info")])
        dlg = page.get_by_role("dialog").or_(page.get_by_role("alertdialog")).last
        dlg.wait_for()
        settle(page, 2000)
        btn = dlg.get_by_role("button", name=re.compile(r"^(Approve|Confirm)")).last
        wstep(page, "c17", side, ADMIN, u, f"The bulk approve dialog. {btn.inner_text().strip()}.", click=btn)
        dlg.wait_for(state="hidden", timeout=60_000)
        settle(page, 3000)
        p = payment(side, wo, cheque_number=st["cheques"]["H"])
        t = (p.get("tds") or [{}])[0]
        w.check("c17", ADMIN, f"DB: bulk approve took {rs(f['tds'])} Vendor from the cheque, payment "
                f"{rs(f['vendor_gets'])} Reconciliation Pending, cheque Issued",
                f"tds {t.get('tds_amount')} {t.get('borne_by')}; payment {p.get('amount')} {p.get('status')}; cheque "
                f"{p.get('cheque_status')}",
                t.get("tds_amount") == f["tds"] and t.get("borne_by") == "Vendor" and p.get("amount") == f["vendor_gets"]
                and p.get("status") == "Reconciliation Pending" and p.get("cheque_status") == "Issued")

        # c11 setup: cancel F's cheque, then an Online payment on F raised after it
        no = st["cheques"]["F"]
        sidebar(page, "Cheque Tracker")
        settle(page, 2500)
        crow = page.get_by_role("row").filter(has_text=no)
        crow.first.wait_for(timeout=30_000)
        wstep(page, "c11", side, ADMIN, u, f"G3 setup. Cheque Tracker: {s['F']['wo']}'s cheque {no}, Approval "
               "Pending. Cancel it.", click=page.get_by_role("button", name=f"Cancel cheque {no}"))
        dlg = page.get_by_role("dialog", name=f"Cancel cheque {no}")
        dlg.wait_for()
        dlg.locator("#cancel-note").fill("Walk: made-up reason, the cheque was lost.")
        settle(page, 800)
        wstep(page, "c11", side, ADMIN, u, "The payment is rejected with the note. Reject and cancel.",
               click=dlg.get_by_role("button", name=re.compile(r"cancel cheque$|^Cancel cheque$")))
        dlg.wait_for(state="hidden", timeout=30_000)
        wo = s["F"]["wo"]
        open_wo(page, "c11", side, ADMIN, u, wo)
        try:
            rejected_listed(page, side, u)
        except Exception as e:
            traceback.print_exc()
            w.check("c19", ADMIN, "the Rejected cheque payment's row and reason were read", f"{type(e).__name__}: "
                    f"{str(e).splitlines()[0][:160]}", False)
        dlg = request_dialog(page, "c11", side, ADMIN, u, wo, f"{wo}: Request Payment, Online, ₹9,800 (the Work "
                             "Order is paid another way after the cancel).")
        type_amount(page, dlg, 9_800)
        submit(page, dlg, "c11", side, ADMIN, u, "Online ₹9,800, auto-approved (below ₹15,000). Confirm.")
        st["f_online"] = payment(side, wo, mode_of_payment="Online")

        # c13: G, born Approved at ₹29,401
        f = fc(side, "G")
        wo = s["G"]["wo"]
        chq = round(f["vendor_gets"] + 1)
        w.check("c13", ADMIN, "the claim's example vendor rate, 2%", f"{pct(f['rate'])}%", f["rate"] == 2, kind="info")
        open_wo(page, "c13", side, ADMIN, u, wo, f" (vendor rate {pct(f['rate'])}%)")
        dlg = request_dialog(page, "c13", side, ADMIN, u, wo, f"{wo}: Request Payment.")
        type_amount(page, dlg, AMOUNT)
        mode_cheque(dlg).click()
        box(dlg).wait_for(timeout=20_000)
        no = cheque_no()
        fill_cheque(page, dlg, chq, no)
        note = dlg.get_by_text(re.compile(r"^You hold L1 approval"))
        text = hint(dlg).inner_text() if hint(dlg).count() else ""
        submit(page, dlg, "c13", side, ADMIN, u, f"An Admin (holds L1) requests {rs(AMOUNT, False)} by Cheque {no} for "
               f"{rs(chq)} (₹1 over {rs(f['vendor_gets'])}): \"{text}\"; the dialog says it is approved at once. "
               "Confirm.", pins=[pin(hint(dlg), text, "info")] + ([pin(note, "born Approved", "info")] if note.count() else []))
        st["cheques"]["G"] = no
        p = payment(side, wo, cheque_number=no)
        t = (p.get("tds") or [{}])[0]
        left = round(AMOUNT - chq, 2)
        w.check("c13", ADMIN, f"DB: born Approved, {rs(left)} Vendor on a {rs(AMOUNT)} gross, payment {rs(chq)}",
                f"status {p.get('status')}; tds {t.get('tds_amount')} {t.get('borne_by')} gross {t.get('gross_amount')}; "
                f"payment {p.get('amount')}",
                p.get("status") in ("Approved", "Reconciliation Pending") and t.get("tds_amount") == left
                and t.get("borne_by") == "Vendor" and t.get("gross_amount") == AMOUNT and p.get("amount") == chq)


def _line(text: str) -> str:
    return next((ln for ln in text.splitlines() if "requested ·" in ln), "")


def online_approve(page, side, u, new_rate):
    """c15 (and c7's before): approve slot I's Online request after the rate edit; Company Bears TDS offered."""
    st = state[side]
    wo = st["slots"]["I"]["wo"]
    old = st["slots"]["I"]["rate"]
    open_wo(page, "c15", side, ADMIN, u, wo, f" after the vendor's rate went {pct(old)}% → {new_rate}%")
    trow = online_row(page, rs(AMOUNT, False), "Requested")
    txt = trow.first.inner_text().replace("\n", " ") if trow.count() else ""
    new_tds = round(AMOUNT * new_rate / 100, 2)
    w.check("c15", ADMIN, f"the waiting Online row moves to the new rate: {rs(new_tds, False)} TDS", txt,
            rs(new_tds, False) in txt)
    wstep(page, "c15", side, ADMIN, u, f"The waiting Online row now reads {rs(new_tds, False)} TDS ({new_rate}%): "
           "Online follows the vendor's rate until approval.", pins=[pin(trow, f"{new_rate}% now", "info")])
    text = approve_row(page, side, "c15", u, wo, "Online payment",
                       lambda d: [pin(d.get_by_text(re.compile(r"TDS @")), "TDS at the day's rate", "info")])
    want = f"TDS @ {new_rate}% − {rs(new_tds)}"
    w.check("c15", ADMIN, f"the Online approve dialog shows the day's rate: \"{want}\"", " ".join(text.split())[:300],
            want in " ".join(text.split()))
    p = payment(side, wo, mode_of_payment="Online")
    t = (p.get("tds") or [{}])[0]
    w.check("c15", ADMIN, f"DB: approval took the day's {new_rate}%: {rs(new_tds)} Vendor, payment "
            f"{rs(AMOUNT - new_tds)}", f"tds {t.get('tds_amount')} {t.get('tds_percentage')}% {t.get('borne_by')}; "
            f"payment {p.get('amount')} {p.get('status')}",
            t.get("tds_amount") == new_tds and t.get("borne_by") == "Vendor" and p.get("amount") == AMOUNT - new_tds)
    if side == "before":
        w.check("c7", ADMIN, f"before: Online took the approval-day rate {new_rate}% ({rs(new_tds)})",
                f"{t.get('tds_amount')} at {t.get('tds_percentage')}%", t.get("tds_amount") == new_tds, kind="info")
    open_wo(page, "c15", side, ADMIN, u, wo)
    trow = online_row(page, rs(AMOUNT - new_tds, False), "Approved")
    btn = trow.get_by_role("button", name="Company Bears TDS")
    offered = btn.count() > 0
    w.check("c15", ADMIN, "Company Bears TDS is offered on the approved Online payment", str(offered), offered)
    wstep(page, "c15", side, ADMIN, u, "The approved Online payment offers Company Bears TDS"
           + (" (before: how Company was reached)." if side == "before" else ", as before."),
           pins=[pin(btn if offered else trow, "Company Bears TDS" if offered else "not offered",
                     "info" if offered else "must")])


def admin_setup(side: str) -> None:
    """c8 set-up when the data has no vendor without a rate: Edit Vendor puts D's vendor at 0% before the request."""
    st = state[side]
    if not st["slots"]["D"].get("made"):
        return
    u = st["users"][ADMIN]
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        edit_rate(page, side, "c8", u, "D", 0)


def admin_before(side: str) -> None:
    st = state[side]
    u = st["users"][ADMIN]
    s = st["slots"]
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        new = 1 if s["I"]["rate"] != 1 else 2
        edit_rate(page, side, "c7", u, "I", new)
        online_approve(page, side, u, new)


def admin_c18(side: str) -> None:
    """c18 on A's Work Order (A approved, Reconciliation Pending, until the bank import): the badge's count and hover
    against the DB, a mouse click scrolls to the cheques card with no focus ring, Tab shows the ring and Enter
    scrolls; then a Work Order with no waiting cheque payment has no badge. A short viewport, so the card starts out
    of view."""
    st = state[side]
    u = st["users"][ADMIN]
    s = st["slots"]
    wo = s["A"]["wo"]
    with session(ENVS[side], u, a.password) as (page, _):
        page.set_viewport_size({"width": 1280, "height": 720})
        open_wo(page, "c18", side, ADMIN, u, wo, " (its cheque payment waits for the bank)")
        pend = pending(side, "Service Requests", wo)
        n = len(pend)
        st["c18_count"] = n
        total = round(sum(cheque_amount(p) for p in pend), 2)
        wants = ([f"{n} cheque payment{'' if n == 1 else 's'} pending · {rr(total)}"]
                 + [f"Cheque {p['cheque_no']} · {rr(cheque_amount(p))} · {p['status']}" for p in pend]
                 + ['Shown in "Cheques issued for this WO" until the bank pays them. Click to go there.'])
        card = page.locator("#cheques-issued-card")
        b = badge(page)
        if b.count():
            b.first.scroll_into_view_if_needed()
        seen0, y0 = in_view(page, card) if card.count() else (False, None)
        if b.count():
            look = b.first.evaluate("e => ({tag: e.tagName, text: e.innerText.replace(/\\s+/g, ' ').trim(), "
                                    "bg: getComputedStyle(e).backgroundColor, color: getComputedStyle(e).color, "
                                    "pill: getComputedStyle(e.querySelector('span')).borderRadius})")
            w.check("c18", ADMIN, "the badge is a <button> that looks as before: \"Cheque Pending\" and a round count "
                    "pill, yellow (bg yellow-50 rgb(254, 252, 232), text yellow-800 rgb(133, 77, 14))", json.dumps(look),
                    look["tag"] == "BUTTON" and look["text"] == f"Cheque Pending {n}"
                    and look["bg"] == "rgb(254, 252, 232)" and look["color"] == "rgb(133, 77, 14)"
                    and look["pill"].startswith("9999"))
        text = badge_step(page, "c18", side, ADMIN, u, f"DB: {n} cheque payment(s) of {wo} not Paid / Rejected, "
                          f"{rr(total)} in all. The badge says {n}; the hover gives the total and each cheque. "
                          "Click the badge.", n, wants=wants, click=b if b.count() else None)
        if not text:
            return
        page.wait_for_timeout(1500)
        vh = page.viewport_size["height"]
        seen1, y1 = in_view(page, card) if card.count() else (False, None)
        w.check("c18", ADMIN, "the cheques card was out of view before the click (so the scroll shows)",
                f"card top {y0}px, viewport {vh}px", not seen0, kind="info")
        w.check("c18", ADMIN, "a mouse click scrolls the \"Cheques issued for this WO\" card into view",
                f"card top {y0}px before, {y1}px after; viewport {vh}px", seen1)
        if card.count():
            wstep(page, "c18", side, ADMIN, u, f"After the click the page has scrolled: the cheques card's top is at "
                  f"{y1}px.", pins=[pin(card.get_by_text("Cheques issued for this WO").first,
                                        "scrolled here" if seen1 else "not in view", "info" if seen1 else "must")])
        ring1 = shadow(b)
        page.mouse.move(5, 5)
        b.first.scroll_into_view_if_needed()
        page.wait_for_timeout(600)
        clean = ring_px(ring1) == 0
        focused1 = b.first.evaluate("e => e === document.activeElement")
        w.check("c18", ADMIN, "after the mouse click the badge (focused by the click) has no focus ring (computed "
                "box-shadow spread 0px)", f"focused: {focused1} | ring: {ring1}", clean)
        wstep(page, "c18", side, ADMIN, u, "Back up to the badge after the click: no focus ring around it.",
              pins=[pin(b, "no ring after a click" if clean else "ring after a click", "info" if clean else "must")])
        # keyboard: from the card's title, Tab to the badge, Enter
        txn_title(page).click()
        page.keyboard.press("Tab")
        page.wait_for_timeout(500)
        focused = b.first.evaluate("e => e === document.activeElement")
        ring2 = shadow(b)
        w.check("c18", ADMIN, "Tab from the card's title focuses the badge and shows a thin ring (box-shadow "
                "spread 1-2px)", f"focused: {focused} | ring: {ring2}", focused and 0 < ring_px(ring2) <= 2)
        seen2, y2 = in_view(page, card)
        wstep(page, "c18", side, ADMIN, u, "Keyboard: click the title \"Transaction Details\", Tab: the badge has the "
              "thin yellow ring. Enter.", pins=[pin(b, "keyboard focus ring", "info" if focused else "must")])
        page.keyboard.press("Enter")
        page.wait_for_timeout(1500)
        seen3, y3 = in_view(page, card)
        w.check("c18", ADMIN, "Enter scrolls the cheques card into view", f"card top {y2}px before, {y3}px after",
                seen3 and not seen2)
        wstep(page, "c18", side, ADMIN, u, f"After Enter: the cheques card's top is at {y3}px.",
              pins=[pin(card.get_by_text("Cheques issued for this WO").first,
                        "scrolled here" if seen3 else "not in view", "info" if seen3 else "must")])
        # Space, from the badge still focused after Enter
        b.first.scroll_into_view_if_needed()
        page.wait_for_timeout(600)
        seen4, y4 = in_view(page, card)
        still = b.first.evaluate("e => e === document.activeElement")
        page.keyboard.press("Space")
        page.wait_for_timeout(1500)
        seen5, y5 = in_view(page, card)
        w.check("c18", ADMIN, "Space on the focused badge scrolls the cheques card into view",
                f"focused: {still}; card top {y4}px before, {y5}px after", still and seen5 and not seen4)
        wstep(page, "c18", side, ADMIN, u, f"Back at the badge (still focused), Space: the cheques card's top is at "
              f"{y5}px.", pins=[pin(card.get_by_text("Cheques issued for this WO").first,
                                    "scrolled here" if seen5 else "not in view", "info" if seen5 else "must")])
        # no waiting cheque payment: no badge
        used = {r["wo"] for r in s.values()}
        cands = [r["wo"] for r in st["facts"]["wos"] if r["wo"] not in used][:10]
        found = py(ENVS[side], "pending", PENDING, json.dumps([["Service Requests", x] for x in cands]))
        free = next((x for x in cands if not found.get(x)), None)
        if free is None:
            w.check("c18", ADMIN, "a Work Order with no waiting cheque payment to show no badge", "none found among "
                    f"{len(cands)}", False, kind="should")
            return
        tall(page)
        open_wo(page, "c18", side, ADMIN, u, free, " (DB: no cheque payment waiting)")
        no_badge(page, "c18", side, ADMIN, u, f"{free}: DB has no waiting cheque payment; the header has no badge.")


def rejected_listed(page, side: str, u: str) -> None:
    """c19, on F's Work Order page right after the Admin's Cancel cheque rejected F's payment (before the bank import,
    which pays that cheque anyway: G3): the Rejected cheque payment is listed, with its reason."""
    st = state[side]
    s, ch = st["slots"], st["cheques"]
    wo = s["F"]["wo"]
    p = payment(side, wo, cheque_number=ch["F"])
    trow = txn_row(page, f"Cheque {ch['F']}")
    txt = trow.first.inner_text().replace("\n", " ") if trow.count() else ""
    w.check("c19", ADMIN, f"DB {p.get('status')}: the Rejected cheque payment is listed", txt[:200] or "no row",
            trow.count() == 1 and "Rejected" in txt)
    why = trow.get_by_role("button", name="Show rejection reason")
    if not why.count():
        w.check("c19", ADMIN, "the Rejected row shows its reason (the red note icon)", "no icon", False)
        wstep(page, "c19", side, ADMIN, u, "The Rejected cheque payment's row.",
              pins=[pin(trow if trow.count() else txn_title(page),
                        "no reason icon" if trow.count() else "not listed", "must")])
        return
    why.first.hover()
    pop = page.locator("[data-radix-popper-content-wrapper]").filter(has_text="made-up reason").first
    try:
        pop.wait_for(timeout=10_000)
        reason = pop.inner_text().replace("\n", " ")
    except Exception:
        reason = ""
    w.check("c19", ADMIN, "hovering its note shows the reason given at Cancel cheque", reason[:200] or "no popover",
            "made-up reason, the cheque was lost" in reason)
    wstep(page, "c19", side, ADMIN, u, f"Rejected: listed with chip Cheque {ch['F']}; the note shows the reason.",
          pins=[pin(trow, "Rejected, listed", "info")] + ([pin(pop, "the reason", "info")] if reason else []))
    page.mouse.move(5, 5)


def admin_after_import(side: str) -> None:
    """After the bank import: c19 (A's Paid cheque payment is listed and the badge drops; F's Rejected one is read
    before the import, by rejected_listed) and c5 (B, Company, Paid: listed with no Company Bears TDS)."""
    st = state[side]
    u = st["users"][ADMIN]
    s = st["slots"]
    ch = st["cheques"]
    fa = fc(side, "A")
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        wo = s["A"]["wo"]
        open_wo(page, "c19", side, ADMIN, u, wo, " after the bank import")
        p = payment(side, wo, cheque_number=ch["A"])
        trow = txn_row(page, f"Cheque {ch['A']}")
        txt = trow.first.inner_text().replace("\n", " ") if trow.count() else ""
        ok = trow.count() == 1 and rr(fa["vendor_gets"]) in txt and "Paid" in txt
        w.check("c19", ADMIN, f"DB {p.get('status')}: the Paid cheque payment is listed with its chip \"Cheque "
                f"{ch['A']}\" and To be paid {rr(fa['vendor_gets'])} (the cheque)", txt[:200] or "no row", ok)
        wstep(page, "c19", side, ADMIN, u, f"Paid by the bank import: Transaction Details now lists it, chip Cheque "
              f"{ch['A']}, To be paid {rr(fa['vendor_gets'])}.",
              pins=[pin(trow if trow.count() else txn_title(page),
                        "listed once Paid" if ok else "not listed as claimed", "info" if ok else "must")])
        before_n = st.get("pend_a_before_import", st.get("c18_count"))
        pend = pending(side, "Service Requests", wo)
        n = badge_count(page)
        # the import's cheques on this Work Order (slots can share one): each now Paid drops the badge by one
        paid = db_state(side, wo)["wos"][wo]
        k = sum(1 for x in paid for slot in ("A", "E", "B")
                if s[slot]["wo"] == wo and x.get("cheque_number") == ch[slot] and x.get("status") == "Paid")
        want_n = (before_n or 0) - k
        w.check("c19", ADMIN, f"the badge drops by the {k} cheque payment(s) of this WO the import made Paid: "
                f"{before_n} → {want_n} (gone at 0); DB now {len(pend)}",
                "no badge" if n is None else f"Cheque Pending {n}",
                len(pend) == want_n and ((n is None and want_n == 0) or n == want_n))
        wstep(page, "c19", side, ADMIN, u, f"The header: {'no badge' if n is None else f'Cheque Pending {n}'} (was "
              f"{before_n} before the import).",
              pins=[pin(badge(page) if n is not None else txn_title(page),
                        f"{before_n} → {'none' if n is None else n}", "info")])

        # c5: B (Company) Paid by the same import
        wo = s["B"]["wo"]
        open_wo(page, "c5", side, ADMIN, u, wo, " after the bank import")
        p = payment(side, wo, cheque_number=ch["B"])
        w.check("c5", ADMIN, "DB: the bank import made the Company cheque payment Paid, its cheque Cleared",
                f"{p.get('status')} {p.get('amount')} cheque {p.get('cheque_status')}",
                p.get("status") == "Paid" and p.get("cheque_status") == "Cleared")
        trow = txn_row(page, f"Cheque {ch['B']}")
        bears = trow.get_by_role("button", name="Company Bears TDS").count()
        w.check("c5", ADMIN, "once Paid it is listed, with no Company Bears TDS", f"{trow.count()} rows, {bears} "
                "buttons; " + (trow.first.inner_text().replace("\n", " ")[:160] if trow.count() else ""),
                trow.count() == 1 and bears == 0)
        wstep(page, "c5", side, ADMIN, u, f"Paid: the Company cheque payment {ch['B']} is listed, no Company Bears TDS.",
              pins=[pin(trow if trow.count() else txn_title(page),
                        "listed, no Company Bears TDS" if trow.count() else "not listed",
                        "info" if trow.count() else "must")])



# ---------------------------------------------------------------- the Accountant

HEADER = ["S.N.", "Tran. Id", "Value Date", "Cheque. No./Ref. No.", "Transaction Remarks",
          "Withdrawal Amt (INR)", "Deposit Amt (INR)", "Balance (INR)"]


def statement(lines, tag) -> str:
    path = out / "files" / f"walk-icici-{date.today():%Y%m%d}-{random.randrange(10**6)}.csv"
    path.parent.mkdir(exist_ok=True)
    with path.open("w", newline="") as fh:
        wr = csv.writer(fh, quoting=csv.QUOTE_ALL)
        wr.writerow(HEADER)
        for n, (no, amount) in enumerate(lines, 1):
            wr.writerow([n, f"S{random.randrange(10**8, 10**9)}", date.today().strftime("%d/%b/%Y"), no,
                         f"CLG/WALK MADE-UP VENDOR {tag}/HSB", f"{amount:.2f}", "", "0.00"])
    return str(path)


def acc_after(side: str) -> None:
    st = state[side]
    u = st["users"][ACC]
    s = st["slots"]
    ch = st["cheques"]
    fa, fe, ff = fc(side, "A"), fc(side, "E"), fc(side, "F")
    st["pend_a_before_import"] = len(pending(side, "Service Requests", s["A"]["wo"]))
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        sidebar(page, "Cheque Tracker")
        settle(page, 2500)
        crow = page.get_by_role("row").filter(has_text=ch["A"])
        crow.first.wait_for(timeout=30_000)
        issued = "Issued" in crow.first.inner_text()
        w.check("c4", ACC, f"the Cheque Tracker shows cheque {ch['A']} Issued", crow.first.inner_text()[:160].replace("\n", " "), issued)
        wstep(page, "c4", side, ACC, u, f"Cheque Tracker: {s['A']['wo']}'s cheque {ch['A']} for {rs(fa['vendor_gets'], False)} "
               "is Issued.", pins=[pin(crow, "Issued", "info")])

        lines = [(ch["A"], fa["vendor_gets"]), (ch["E"], fe["vendor_gets"]), (ch["F"], ff["vendor_gets"]),
                 (ch["B"], AMOUNT)]
        sidebar(page, "Bulk Import Transactions")
        page.get_by_role("heading", name="Bulk Import Transactions").wait_for()
        wstep(page, "c10", side, ACC, u, "Bulk Import Transactions. Import statement.",
               click=page.get_by_role("button", name="Import statement"))
        dlg = page.get_by_role("dialog", name="Import a bank statement")
        dlg.get_by_role("combobox", name="Source").click()
        page.get_by_role("option", name="ICICI bank statement").click()
        dlg = page.get_by_role("dialog", name=re.compile(r"^Import an? "))
        tag = "W" + "".join(random.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(5))
        dlg.locator("input[type=file]").set_input_files(statement(lines, tag))
        settle(page, 1000)
        wstep(page, "c10", side, ACC, u, f"Source ICICI bank statement; a statement made at run time with four cheque "
               f"lines: {ch['A']} ({rs(fa['vendor_gets'], False)}, approved), {ch['E']} (still Requested), {ch['F']} "
               f"(cancelled), {ch['B']} ({rs(AMOUNT, False)}, approved, Company). Read statement.", click=dlg.get_by_role("button", name="Read statement", exact=True))
        imp = dlg.get_by_role("button", name=re.compile(r"^Import \d+ transfers?$"))
        imp.wait_for(timeout=60_000)
        read_n = int(re.search(r"\d+", imp.inner_text()).group())
        w.check("c10", ACC, f"the statement's {len(lines)} cheque lines are all read", imp.inner_text(),
                read_n == len(lines))
        wstep(page, "c10", side, ACC, u, f"Check: {read_n} transfers read (of {len(lines)}). Import.", click=imp)
        dlg.get_by_text(re.compile(r"transfers? imported")).wait_for(timeout=120_000)
        settle(page, 2000)
        wstep(page, "c10", side, ACC, u, "Imported. Finish later.",
               click=dlg.get_by_role("button", name="Finish later"))
        settle(page, 2500)
        page.reload()
        settle(page, 4000)
        page.get_by_role("button", name=re.compile(r"^All \d")).first.click()
        settle(page, 2000)
        page.get_by_placeholder(re.compile(r"^Search remarks")).fill(tag)
        settle(page, 3000)
        dbs = db_state(side, s["A"]["wo"], s["E"]["wo"], s["F"]["wo"], s["B"]["wo"],
                       cheques=[ch["A"], ch["E"], ch["F"], ch["B"]])
        for slot, cid in (("A", "c10"), ("E", "c10"), ("F", "c11"), ("B", "c5")):
            no = ch[slot]
            row = page.get_by_role("row").filter(has_text=f"Cheque {no}")
            row.first.wait_for(timeout=30_000)
            text = row.first.inner_text().replace("\n", " ")
            wstep(page, cid, side, ACC, u, f"The line for cheque {no}: {text[:220]}",
                   pins=[pin(row, {"A": "approved cheque: cleared", "E": "G1: brought forward",
                                   "F": "G3: double payment warning",
                                   "B": "Company cheque: cleared"}[slot], "info")])
            r = (dbs["rows"].get(no) or [{}])[0]
            st.setdefault("lines", {})[slot] = r
        def of_cheque(slot):
            return next(p for p in dbs["wos"][s[slot]["wo"]] if p.get("cheque_number") == ch[slot])
        pa = of_cheque("A")
        w.check("c10", ACC, f"DB: A's payment Paid at {rs(fa['vendor_gets'])}, its cheque Cleared",
                f"{pa['status']} {pa['amount']} cheque {pa['cheque_status']}",
                pa["status"] == "Paid" and pa["amount"] == fa["vendor_gets"] and pa["cheque_status"] == "Cleared")
        pe_ = of_cheque("E")
        te = (pe_.get("tds") or [{}])[0]
        line_e = st["lines"]["E"]
        w.check("c10", ACC, f"G1, DB: E's payment approved by the import, {rs(fe['tds'])} Vendor from the cheque, Paid "
                f"{rs(fe['vendor_gets'])}, cheque Cleared; its line Settled, not Mismatched",
                f"{pe_['status']} {pe_['amount']} tds {te.get('tds_amount')} {te.get('borne_by')} cheque "
                f"{pe_['cheque_status']}; line {line_e.get('row_status')}: {line_e.get('outcome_note', '')[:160]}",
                pe_["status"] == "Paid" and pe_["amount"] == fe["vendor_gets"] and te.get("tds_amount") == fe["tds"]
                and te.get("borne_by") == "Vendor" and pe_["cheque_status"] == "Cleared"
                and line_e.get("row_status") != "Mismatched")
        pb, line_b = of_cheque("B"), st["lines"]["B"]
        w.check("c5", ACC, f"DB: the Company cheque's line is Settled, its payment Paid at {rs(AMOUNT)}, cheque Cleared",
                f"line {line_b.get('row_status')}; {pb['status']} {pb['amount']} cheque {pb['cheque_status']}",
                line_b.get("row_status") == "Settled" and pb["status"] == "Paid" and pb["amount"] == AMOUNT
                and pb["cheque_status"] == "Cleared")
        line_f = st["lines"]["F"]
        later = (st.get("f_online") or {}).get("name", "")
        note = line_f.get("outcome_note") or ""
        w.check("c11", ACC, f"G3, DB: the cancelled cheque's line says \"Check for double payment\" naming {later}",
                f"{line_f.get('row_status')}: {note[:300]}", "Check for double payment" in note and later in note)


# ---------------------------------------------------------------- the PO (c14)

def po_part(side: str) -> None:
    st = state[side]
    u = st["users"][PE]
    po = st["po"]
    if not po:
        raise RuntimeError("no PO with a Created term in 15,000-50,000 the Procurement Executive sees")
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        page.route(PHOTO_READ, lambda r: r.fulfill(json={"message": {}}))
        link = find_in_list(page, "Purchase Orders", "PO ID", po["po"], "/purchase-orders/")
        wstep(page, "c14", side, PE, u, f"Purchase Orders › All POs, searched by PO ID: open {po['po']}.", click=link)
        settle(page, 3000)
        acc = page.get_by_text("Payment Details / Refunds").first
        wstep(page, "c14", side, PE, u, "Open Payment Details / Refunds.", click=acc)
        settle(page, 2500)
        term = page.locator("li").filter(has_text=po["label"]).filter(
            has=page.get_by_role("button", name="Request Payment", exact=True)).first
        wstep(page, "c14", side, PE, u, f"The term \"{po['label']}\" ({rs(po['amount'])}): Request Payment.",
               click=term.get_by_role("button", name="Request Payment", exact=True))
        dlg = page.get_by_role("dialog").last
        settle(page, 2000)
        wstep(page, "c14", side, PE, u, "Cheque.", click=dlg.get_by_text("Cheque", exact=True))
        settle(page, 2000)
        text = dlg.inner_text()
        st["po_text"] = text
        (out / f"po-dialog-{side}.txt").write_text(text)
        if side == "after":
            before = state["before"].get("po_text")
            src = "po-dialog-before.txt"
            if before is None and a.before_text:
                src = str(Path(a.before_text).expanduser())
                before = Path(src).read_text()
            same = text == before
            w.check("c14", PE, "the PO dialog in Cheque mode reads exactly as on develop (text and order)",
                    "the before side was not walked in this run" if before is None else
                    f"identical to {src}" if same else f"differs: see {src} / po-dialog-after.txt", same)
        no = cheque_no()
        amount = float(po["amount"])
        fill_cheque(page, dlg, round(amount - 5, 2), no)
        warn = dlg.locator("p.text-amber-700").filter(has_text="you can still request it")
        wtxt = warn.first.inner_text() if warn.count() else ""
        btn = dlg.get_by_role("button", name="Request", exact=True)
        w.check("c14", PE, "a cheque ₹5 off: the soft amber warning, Request still enabled",
                f"{wtxt[:160]} | enabled={btn.is_enabled()}", bool(wtxt) and btn.is_enabled())
        st.setdefault("po_warn", wtxt)
        wstep(page, "c14", side, PE, u, f"Cheque {no} for {rs(amount - 5)} (₹5 off): \"{wtxt}\". Request stays "
               "enabled.", pins=[pin(warn, "soft ±₹2 warning", "info")])
        dlg.locator("#cheque-amount").fill(str(amount))
        settle(page, 1200)
        wstep(page, "c14", side, PE, u, f"Written for {rs(amount)}. Request.", click=btn)
        dlg.wait_for(state="hidden", timeout=30_000)
        settle(page, 3000)
        page.reload()
        settle(page, 4000)
        acc = page.get_by_text("Payment Details / Refunds").first
        acc.click()
        settle(page, 2500)
        txn_shown(page, "c14", PE)
        hidden_row = page.get_by_role("row").filter(has_text=f"Cheque {no}")
        n = hidden_row.count()
        cards = page.get_by_role("row").filter(has_text=no)
        w.check("c14", PE, "the PO page's Transaction Details hides the waiting cheque payment",
                f"{n} rows with its chip", n == 0)
        if side == "after":
            pend = pending(side, "Procurement Orders", po["po"])
            want = hover_want("c14", PE, pend, no)
            badge_step(page, "c14", side, PE, u, f"The PO's Transaction Details header: \"Cheque Pending "
                       f"{len(pend)}\" (DB count); the hover lists \"{want}\" (the cheque line's amount).",
                       len(pend), wants=[want])
        else:
            no_badge(page, "c14", side, PE, u, "Before: the PO's Transaction Details header has no badge.")
        wstep(page, "c14", side, PE, u, f"After the request: Transaction Details does not list the waiting cheque "
               f"payment ({'hidden' if n == 0 else 'listed'}); the cheques card lists cheque {no}.",
               pins=[pin(cards, f"cheque {no} in the cheques card", "info")] if cards.count() else [])
    # the PO-term endpoint and a Work Order cheque
    wo = st["slots"]["A"]["wo"]
    res = py(ENVS[side], "refuse-po-term", REFUSE, "po-term", st["users"][PE], wo, str(AMOUNT), "25000",
             json.dumps({"term": po.get("other_term") or po["term"]}))
    if side == "after":
        w.check("c14", PE, "DB script: create_project_payment (the PO-term endpoint) refuses a Work Order cheque "
                "before writing (no screen calls it for a Work Order)", json.dumps(res)[:300],
                res.get("refused") and "Work Order cheque is requested from the Work Order page" in res.get("message", ""))
    else:
        w.check("c14", PE, "before, DB script: the PO-term endpoint on a Work Order cheque (rolled back)",
                json.dumps(res)[:300], True, kind="info")


def server_rule1(side: str) -> None:
    """c2: the server refuses a Work Order cheque off by more than ₹2 (as the Procurement Executive; rolled back)."""
    st = state[side]
    f = fc(side, "B")
    wo = st["slots"]["B"]["wo"]
    res = py(ENVS[side], "refuse-rule1", REFUSE, "wo", st["users"][PE], wo, str(AMOUNT), str(f["vendor_gets"] - 3))
    w.check("c2", PE, f"DB script: create_payment_request_for_service refuses {rs(f['vendor_gets'] - 3)} on "
            f"{rs(AMOUNT)} (₹3 off) by Rule 1, nothing made", json.dumps(res)[:300],
            bool(res.get("refused")) and "Write this Work Order's cheque for" in res.get("message", ""))


def gst_check(side: str) -> None:
    st = state[side]
    if "GST" not in st["slots"]:
        return
    res = py(ENVS[side], "gst-forecast", GST_FORECAST, st["users"][PE], st["slots"]["GST"]["wo"], "10000")
    answer = res.get("forecast") or {}
    w.check("c16", PE, "DB: the server's forecast for a GST payment by cheque is no TDS (None), so the cheque is the "
            "whole amount", json.dumps(res), "forecast" in answer and answer["forecast"] is None)


# ---------------------------------------------------------------- c16 alone (--only c16)

# A GST-on Work Order the Procurement Executive sees, with GST left to pay, no GST request waiting, a Payee, and a
# vendor with a TDS rate (so "no TDS" differs from a base payment). gst is stored as the text "true".
GST_PICK = r'''
import json, sys
import frappe
from nirmaan_stack.api.payments.payment_summary import get_payment_summary
from nirmaan_stack.api.payees.vendor_payee import get_vendor_account
from nirmaan_stack.services import payment_tds
pe, acc, need = sys.argv[1], sys.argv[2], float(sys.argv[3])
frappe.set_user(pe)
mine = frappe.get_list("Service Requests", filters={"status": "Approved", "gst": "true"}, pluck="name",
                       order_by="name asc", limit_page_length=0)
frappe.set_user(acc)
theirs = set(frappe.get_list("Service Requests", filters={"name": ["in", mine or [""]]}, pluck="name",
                             limit_page_length=0))
frappe.set_user("Administrator")
for name in mine:
    wo = frappe.db.get_value("Service Requests", name, ["vendor", "project"], as_dict=True)
    if name not in theirs or frappe.db.get_value("Projects", wo.project, "status") == "CEO Hold":
        continue
    if frappe.db.count("GST Payment Request", {"work_order": name, "status": "Pending"}):
        continue
    rate = payment_tds.vendor_rate(wo.vendor)
    try:
        if not rate or not (get_vendor_account(wo.vendor) or {}).get("payee"):
            continue
        limit = get_payment_summary("Service Requests", name).get("limit") or {}
    except Exception:
        continue
    left = ((limit.get("caps") or {}).get("gst") or {}).get("cap", 0)
    if limit.get("gst_on") and left >= need:
        print(json.dumps({"wo": name, "vendor": wo.vendor, "rate": rate, "gst_left": left}))
        break
else:
    print(json.dumps({}))
'''

# The server's one direct GST path: the Administrator account raises a GST payment by cheque. A cheque ₹1 short,
# then the whole GST left. Rolled back each time (frappe.db.commit is a no-op here): the env's DB keeps nothing. The
# made-up cheque photo is a File, as the server needs one; a rollback drops only its row, so any bytes the env's file
# storage wrote would stay (none were left in the envs' private/files on the first runs).
GST_DIRECT = r'''
import json, sys
import frappe
from frappe.utils import nowdate
from nirmaan_stack.api.payments.project_payments import create_payment_request_for_service
frappe.db.commit = lambda *a, **k: None
wo, amount = sys.argv[1], float(sys.argv[2])
frappe.set_user("Administrator")
def attempt(cheque):
    no = "9" + frappe.generate_hash(length=8).translate(str.maketrans("abcdef", "123456"))[:8]
    f = frappe.get_doc({"doctype": "File", "file_name": f"walk-made-up-cheque-{no}.png", "is_private": 1,
                        "content": b"\x89PNG\r\n\x1a\n" + no.encode()}).insert(ignore_permissions=True)
    try:
        res = json.loads(create_payment_request_for_service(json.dumps({
            "doctype": "Service Requests", "docname": wo, "amount": amount, "is_gst_payment": 1,
            "mode_of_payment": "Cheque", "bank": "ICICI Bank", "cheque_no": no, "cheque_date": nowdate(),
            "cheque_amount": cheque, "cheque_attachment": f.file_url})))
    except Exception as e:
        frappe.db.rollback()
        return {"refused": True, "message": str(e)[:300]}
    p = frappe.db.get_value("Project Payments", res["name"], ["name", "status", "amount", "is_gst_payment",
                                                              "mode_of_payment", "cheque"], as_dict=True)
    c = frappe.db.get_value("Cheques", p.cheque, ["status", "cheque_no"], as_dict=True) if p.cheque else {}
    lines = frappe.get_all("Cheque Line", filters={"parent": p.cheque}, fields=["payment_name", "amount"]) if p.cheque else []
    out = {"refused": False, "payment": p, "cheque": c, "lines": lines,
           "tds_rows": frappe.db.count("Payment TDS Deduction", {"project_payment": p.name})}
    frappe.db.rollback()
    return out
print(json.dumps({"short": attempt(amount - 1), "whole": attempt(amount)}, default=str))
'''

GST_STATE = r'''
import json, sys
import frappe
wo = sys.argv[1]
req = frappe.get_all("GST Payment Request", filters={"work_order": wo}, order_by="creation desc", limit=1,
                     fields=["name", "status", "amount", "owner", "project_payment"])
req = req[0] if req else {}
pay = {}
if req.get("project_payment"):
    pay = frappe.db.get_value("Project Payments", req["project_payment"], ["name", "status", "amount",
                              "is_gst_payment", "mode_of_payment", "cheque"], as_dict=True)
    pay["tds_rows"] = frappe.db.count("Payment TDS Deduction", {"project_payment": pay["name"]})
print(json.dumps({"request": req, "payment": pay}, default=str))
'''

GST_ASK = 1000   # the Procurement Executive's GST request: small, so the Work Order keeps GST left for a rerun


def gst_pick(side: str) -> None:
    st = state[side]
    task = ENVS[side]
    st["users"] = u = users(task)
    r = py(task, f"gst-pick-{side}", GST_PICK, u[PE], u[ACC], str(GST_ASK * 2))
    if not r:
        raise RuntimeError(f"{side}: no GST Work Order with GST left that the Procurement Executive and the "
                           "Accountant see")
    st["slots"] = {"GST": r}
    (out / f"slots-{side}.json").write_text(json.dumps(st["slots"], indent=1, default=str))
    print(side, r)


def gst_dialog(page, side, role, user, wo, why):
    """Work Orders › the WO › Request Payment › Pay for GST: the open dialog."""
    open_wo(page, "c16", side, role, user, wo, why)
    dlg = request_dialog(page, "c16", side, role, user, wo, f"{wo}: Request Payment.")
    wstep(page, "c16", side, role, user, "Pay for: choose GST.", click=dlg.get_by_text("GST", exact=True).first)
    settle(page)
    return dlg


def no_mode(dlg) -> bool:
    return dlg.get_by_text("Mode of Payment").count() == 0 and dlg.locator("#pay-mode-cheque").count() == 0


def gst_admin(side: str) -> None:
    """The Administrator system account: Pay for GST › Full Amount (the whole GST left) shows no Mode of Payment; Cancel."""
    r = state[side]["slots"]["GST"]
    wo = r["wo"]
    subprocess.run([DEVENV, "run", ENVS[side], "set-admin-password", a.password], check=True, capture_output=True)
    with session(ENVS[side], SYS, a.password) as (page, _):
        tall(page)
        dlg = gst_dialog(page, side, SYS, SYS, wo, f" (GST on, {rs(r['gst_left'])} GST left; vendor rate "
                         f"{pct(r['rate'])}%)")
        full = dlg.get_by_text("Full Amount (GST)", exact=True)
        wstep(page, "c16", side, SYS, SYS, f"Full Amount (GST): the whole GST left, {rs(r['gst_left'])}.", click=full)
        settle(page)
        send = dlg.get_by_role("button", name="Send to Accountant")
        shown = no_mode(dlg)
        w.check("c16", SYS, f"{side}: the Administrator's Pay for GST offers no Cheque (no Mode of Payment) and its "
                "button is Send to Accountant", f"no Mode of Payment: {shown}; Send to Accountant: {send.count() > 0}",
                shown and send.count() > 0, kind="info")
        wstep(page, "c16", side, SYS, SYS, f"{'Before' if side == 'before' else 'After'}: GST chosen as the "
              "Administrator system account: \"Goes to the Accountant first\", no Mode of Payment, no Cheque. The "
              "dialog sends every GST payment to the Accountant, this account's too, so no screen makes a GST cheque.",
              pins=[pin(dlg.get_by_text(re.compile(r"^Goes to the Accountant first")), "no Mode of Payment: no "
                        "Cheque, Online once approved", "info"),
                    pin(send, "Send to Accountant", "info")])
        dlg.get_by_role("button", name="Cancel").click()


def gst_server(side: str) -> None:
    """The server's direct GST path as the Administrator account (rolled back): the checks c16 claims."""
    r = state[side]["slots"]["GST"]
    left = r["gst_left"]
    res = py(ENVS[side], f"gst-direct-{side}", GST_DIRECT, r["wo"], str(left))
    short, whole = res["short"], res["whole"]
    if side == "before":
        w.check("c16", SYS, "before, DB script (rolled back): develop refuses any Work Order cheque, GST or not",
                json.dumps(res)[:400], short.get("refused") and whole.get("refused"), kind="info")
        return
    w.check("c16", SYS, f"DB script (rolled back), Administrator: a GST cheque ₹1 short ({rs(left - 1)} on "
            f"{rs(left)}) is refused, the whole amount exactly", json.dumps(short)[:300],
            bool(short.get("refused")) and "the whole amount requested" in short.get("message", ""))
    p, c = whole.get("payment") or {}, whole.get("cheque") or {}
    lines = whole.get("lines") or []
    w.check("c16", SYS, f"DB script (rolled back), Administrator: the GST cheque payment is the whole {rs(left)}, "
            "is_gst_payment 1, no Payment TDS Deduction row (vendor rate " + pct(r["rate"]) + "%)",
            json.dumps({k: whole.get(k) for k in ("refused", "payment", "tds_rows")}, default=str)[:300],
            not whole.get("refused") and p.get("amount") == left and p.get("is_gst_payment") == 1
            and whole.get("tds_rows") == 0)
    w.check("c16", SYS, "DB script (rolled back): the cheque line is the payment, the cheque Issued, the payment "
            "born Approved and moved to Reconciliation Pending (the Administrator holds every approval)",
            json.dumps({"lines": lines, "cheque": c, "status": p.get("status")}, default=str)[:300],
            len(lines) == 1 and lines[0].get("payment_name") == p.get("name") and lines[0].get("amount") == left
            and c.get("status") == "Issued" and p.get("status") == "Reconciliation Pending")


def gst_pe(side: str) -> None:
    """Context: a Procurement Executive's GST payment is a request to the Accountant, with no Mode of Payment."""
    st = state[side]
    r = st["slots"]["GST"]
    u = st["users"][PE]
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        dlg = gst_dialog(page, side, PE, u, r["wo"], " (context: why no person makes a GST cheque)")
        type_amount(page, dlg, GST_ASK)
        send = dlg.get_by_role("button", name="Send to Accountant")
        shown = no_mode(dlg)
        w.check("c16", PE, f"{side}: the Procurement Executive's GST payment has no Mode of Payment and is sent to "
                "the Accountant", f"no Mode of Payment: {shown}", shown, kind="info")
        wstep(page, "c16", side, PE, u, f"GST, {rs(GST_ASK)}: no Mode of Payment. Send to Accountant.", click=send,
              pins=[pin(dlg.get_by_text(re.compile(r"^Goes to the Accountant first")), "a GST request, no mode",
                        "info")])
        dlg.wait_for(state="hidden", timeout=30_000)
        settle(page)
    got = py(ENVS[side], "gst-state", GST_STATE, r["wo"])["request"]
    st["gst_request"] = got.get("name")
    w.check("c16", PE, f"{side}, DB: a Pending GST Payment Request of {rs(GST_ASK)} by the Procurement Executive, "
            "no payment yet", json.dumps(got, default=str),
            got.get("status") == "Pending" and got.get("amount") == GST_ASK and got.get("owner") == u
            and not got.get("project_payment"), kind="info")


def gst_acc(side: str) -> None:
    """Context: the Accountant's Approve in GST Requests makes the GST payment, Online."""
    st = state[side]
    r = st["slots"]["GST"]
    u = st["users"][ACC]
    gpr = st["gst_request"]
    with session(ENVS[side], u, a.password) as (page, _):
        tall(page)
        sidebar(page, "Project Payment & Expense")
        settle(page, 2000)
        wstep(page, "c16", side, ACC, u, "Project Payment & Expense: open GST Requests.",
              click=page.get_by_role("button", name=re.compile(r"^GST Requests")).first)
        settle(page, 2500)
        approve = page.get_by_role("button", name=f"Approve {gpr}")
        approve.wait_for(timeout=30_000)
        wstep(page, "c16", side, ACC, u, f"GST Requests › Pending: {gpr} on {r['wo']}, {rs(GST_ASK)}. Approve.",
              click=approve)
        dlg = page.get_by_role("alertdialog")
        dlg.wait_for()
        settle(page)
        wstep(page, "c16", side, ACC, u, "Approve GST payment: the amount asked, no mode to choose. Approve.",
              click=dlg.get_by_role("button", name=re.compile(r"^Approve ₹")))
        dlg.wait_for(state="hidden", timeout=30_000)
        settle(page)
    got = py(ENVS[side], "gst-state", GST_STATE, r["wo"])
    q, p = got["request"], got["payment"]
    w.check("c16", ACC, f"{side}, DB: the approval made an Approved GST payment of {rs(GST_ASK)}, Online (no cheque), "
            "no Payment TDS Deduction row", json.dumps(got, default=str)[:400],
            q.get("status") == "Approved" and p.get("amount") == GST_ASK and p.get("is_gst_payment") == 1
            and (p.get("mode_of_payment") or "Online") == "Online" and not p.get("cheque") and p.get("tds_rows") == 0,
            kind="info")


C16_PLAN = [(("c16",), gst_pick), (("c16",), gst_admin), (("c16",), gst_server), (("c16",), gst_pe),
            (("c16",), gst_acc)]
# Shown in the claim's card in the page's claim row, which is 200 px wide on a phone: kept short so the row stays
# low. The detail is in the claim, its steps and its checks.
C16_NOT_WALKED = ("No screen makes a GST cheque, before or after: every GST payment, the Administrator's too, goes to "
                  "the Accountant and is paid Online. The server's own path meets the claim (DB checks).")


def merge(first: Path, c16: Path) -> None:
    """The first run's walk with c16 put in from the c16 run. Every step and pin of the first run keeps its number;
    the c16 run's steps are numbered on after the first run's last. Its c16 checks are added to the first run's. The
    first run's own c16 steps and checks stay: dropping them would renumber every later step."""
    if out.resolve() in (first.resolve(), c16.resolve()):
        raise SystemExit("--merge writes into <out dir>, which must be a new folder, not FIRST_WALK or C16_WALK")
    base, extra = json.loads((first / "walk.json").read_text()), json.loads((c16 / "walk.json").read_text())
    shutil.copytree(first / "shots", out / "shots", dirs_exist_ok=True)
    n = len(base["steps"])
    for k, s_ in enumerate(x for x in extra["steps"] if x["change"] == "c16"):
        sid = f"s{n + k + 1:02d}"
        shutil.copyfile(c16 / s_["shot"], out / "shots" / f"{sid}.jpg")
        base["steps"].append(dict(s_, id=sid, shot=f"shots/{sid}.jpg"))
    base["checks"] += [k for k in extra["checks"] if k["change"] == "c16"]
    mine = next(c for c in extra["changes"] if c["id"] == "c16")
    base["changes"] = [mine if c["id"] == "c16" else c for c in base["changes"]]
    base["data_note"] += (f"; c16 walked {extra['walked_at']} on envs {extra['envs']['after']} (after) and "
                          f"{extra['envs']['before']} (before), {extra['data_note']}")
    (out / "walk.json").write_text(json.dumps(base, indent=1))
    print(out / "walk.json", len(base["steps"]), "steps")


def restore(side: str) -> None:
    for vendor, rate in state[side].get("rates", {}).items():
        py(ENVS[side], "restore-rate", SET_RATE, vendor, str(rate))


# ---------------------------------------------------------------- run

def recheck() -> None:
    """Replace the checks an earlier run read wrongly, from the env's DB now, saying so in each. c10: the run read the
    Work Order's newest payment, which on a Work Order shared by several slots is not the cheque's (fixed since). The
    before side's PO-term check ran on the term the screen had just requested, so it showed nothing about a WO cheque."""
    global state
    w.data = json.loads((out / "walk.json").read_text())
    first = out / "walk.first-read.json"
    if not first.exists():   # the run as it was recorded; a later recheck keeps it
        first.write_text(json.dumps(w.data, indent=1))
    state = json.loads((out / "state.json").read_text())
    note = "re-read with --recheck after the run (the run's own read took the wrong record): "
    st = state["after"]
    s, ch = st["slots"], st["cheques"]
    fa, fe = fc("after", "A"), fc("after", "E")
    dbs = db_state("after", s["A"]["wo"], s["E"]["wo"], cheques=[ch["A"], ch["E"]])

    def of_cheque(slot):
        return next(p for p in dbs["wos"][s[slot]["wo"]] if p.get("cheque_number") == ch[slot])
    pa, pe_ = of_cheque("A"), of_cheque("E")
    te = (pe_.get("tds") or [{}])[0]
    line_e = (dbs["rows"].get(ch["E"]) or [{}])[0]
    w.data["checks"] = [k for k in w.data["checks"] if not (k["change"] == "c10" and k["expect"].startswith(
        ("DB: A's payment Paid", "G1, DB: E's payment")))]
    w.check("c10", ACC, f"DB: A's payment ({ch['A']}) Paid at {rs(fa['vendor_gets'])}, its cheque Cleared",
            note + f"{pa['name']} {pa['status']} {pa['amount']} cheque {pa['cheque_status']}",
            pa["status"] == "Paid" and pa["amount"] == fa["vendor_gets"] and pa["cheque_status"] == "Cleared")
    w.check("c10", ACC, f"G1, DB: E's payment ({ch['E']}) approved by the import, {rs(fe['tds'])} Vendor from the "
            f"cheque, Paid {rs(fe['vendor_gets'])}, cheque Cleared; its line Settled, not Mismatched",
            note + f"{pe_['name']} {pe_['status']} {pe_['amount']} tds {te.get('tds_amount')} {te.get('borne_by')} "
            f"cheque {pe_['cheque_status']}; line {line_e.get('row_status')}: {(line_e.get('outcome_note') or '')[:160]}",
            pe_["status"] == "Paid" and pe_["amount"] == fe["vendor_gets"] and te.get("tds_amount") == fe["tds"]
            and te.get("borne_by") == "Vendor" and pe_["cheque_status"] == "Cleared"
            and line_e.get("row_status") != "Mismatched")
    b = state["before"]
    facts = py(ENVS["before"], "pick-before-recheck", PICK, b["users"][PE], b["users"][ADMIN], b["users"][ACC],
               str(AMOUNT))
    term = (facts["po"] or {}).get("term")
    res = py(ENVS["before"], "refuse-po-term", REFUSE, "po-term", b["users"][PE], b["slots"]["A"]["wo"], str(AMOUNT),
             "25000", json.dumps({"term": term}))
    w.data["checks"] = [k for k in w.data["checks"] if not (k["change"] == "c14" and k["expect"].startswith("before, DB"))]
    w.check("c14", PE, "before, DB script: the PO-term endpoint on a Work Order cheque (rolled back)",
            note + f"term {term}: " + json.dumps(res)[:300], True, kind="info")
    for c in w.data["changes"]:
        if c["status"] != "not_walked" and " walk stopped in " not in c["reason"]:
            c.update(status="seen", reason="")


PLAN = {
    "before": [(("c1", "c7", "c9", "c14", "c15", "c18"), pick), (("c1", "c9", "c15", "c18"), pe_before),
               (("c7", "c15"), admin_before), (("c14",), po_part)],
    "after": [(tuple(c["id"] for c in w.data["changes"]), pick), (("c2",), server_rule1),
              (("c8",), admin_setup),
              (("c1", "c2", "c3", "c6", "c7", "c8", "c9", "c10", "c11", "c12", "c13", "c15", "c16", "c17"), pe_after),
              (("c4", "c5", "c6", "c7", "c8", "c11", "c13", "c15", "c17", "c19"), admin_after),
              (("c18",), admin_c18), (("c4", "c5", "c10", "c11", "c19"), acc_after),
              (("c5", "c19"), admin_after_import), (("c14",), po_part), (("c16",), gst_check)],
}
if a.merge:
    merge(*(Path(p).expanduser() for p in a.merge))
    sys.exit(0)
if a.only:
    w.data["changes"] = [c for c in w.data["changes"] if c["id"] == a.only]
    PLAN = {"before": C16_PLAN, "after": C16_PLAN}
for side in ("before", "after"):
    if side not in a.sides or a.recheck:
        continue
    if a.dry:
        gst_pick(side) if a.only else pick(side)
        continue
    for cids, fn in PLAN[side]:
        if not guarded(cids, fn, side):
            if fn in (pick, pe_after, pe_before, gst_pick, gst_pe):
                break
    try:
        restore(side)
    except Exception:
        traceback.print_exc()
    w.save()

if a.dry:
    sys.exit(0)
if a.recheck:
    recheck()
NOT_WALKED = {
    "c16": C16_NOT_WALKED if a.only else (
           "A GST payment is sent to the Accountant as a GST request with no Mode of Payment (step shows it); only "
           "the Administrator system account raises a GST payment directly, so no screen makes a GST cheque. DB: the "
           "server's forecast for a GST cheque is no TDS; pinned by api/payments/test_cheque_request."
           "test_a_wo_gst_payment_cheque_is_written_for_the_whole_amount_untaxed."),
}
if not a.only and "D" not in state["after"].get("slots", {}):
    NOT_WALKED["c8"] = ("No Work Order the Procurement Executive sees has a vendor with no rate and room for a request "
                        "of ₹15,000 or more (below that it is auto-approved at once). Pinned by "
                        "api/payments/test_cheque_request (rate added later).")
if not a.only and "M" not in state["after"].get("slots", {}):
    NOT_WALKED["c6"] = "No Misc / Transport-only Work Order with room was found."
for c in w.data["changes"]:
    if c["status"] == "failed" and " walk stopped in " in c["reason"]:
        continue
    bad = [k for k in w.data["checks"] if k["change"] == c["id"] and not k["ok"] and k["kind"] == "must"]
    musts = [p for s_ in w.data["steps"] if s_["change"] == c["id"] for p in s_["pins"] if p["kind"] == "must"]
    walked = any(x["change"] == c["id"] for x in w.data["steps"] + w.data["checks"])
    if c["id"] in NOT_WALKED and not (bad or musts):
        w.status(c["id"], "not_walked", NOT_WALKED[c["id"]])
        continue
    if not walked:
        w.status(c["id"], "not_walked", "no step or check reached it")
        continue
    w.status(c["id"], "failed" if bad or musts else "seen",
             "; ".join(f"{k['role']}: expected {k['expect']}, saw {k['seen']}" for k in bad))
(out / "state.json").write_text(json.dumps(state, indent=1, default=str))
print(w.save())
