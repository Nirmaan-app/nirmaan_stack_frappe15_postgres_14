#!/usr/bin/env python3
"""Walk Import TDS from Other Project and the TDS Stakeholders setup on a project's TDS tab, as one user.

    python3 .claude/skills/verify/bin/walk_tds_stakeholders.py --task <task> --user <email> --password <pw> \
        [--pair-of <email>] [--setup] [--first-setup]

The projects come from `tds_stakeholders_db.py pick` (for `--pair-of`, else for `--user`): a source project whose
TDS list holds a New Make or Project Custom row with its own datasheet, and a target project with a TDS setup. A
Project Manager to walk is found with `tds_stakeholders_db.py find "Nirmaan Project Manager Profile"`; pass that PM
as `--pair-of` when walking Admin and PMO so all three see the same rows.

1. Sidebar `Projects` -> the target -> the `TDS` tab.
2. `Import from Other Project` -> the source project. Checks the Admin/PMO-only rows: greyed with a disabled tick
   for a role that may not request new (the walk fails if not), tickable for Admin and PMO (who tick one: its
   datasheet is copied as it lands in the cart).
3. `Add to cart` with the ticked rows, then a two-line BOQ Ref in the cart's text box. Nothing is sent.
4. `--setup` (Admin, PMO): `Edit Details` -> `Add TDS Stakeholder` (a made-up company with a logo drawn at run
   time) -> pick it in the Client box -> `Confirm`, then the DB read (`after`) into `db-after.txt`; then
   `Edit Details` again -> `Replace Logo` on the Client box -> `Confirm`, and the DB read `db-after-replace.txt`
   (the project's logo changes, the stakeholder's does not). Without
   `--setup` the walk checks that `Edit Details` is not offered.
5. `--first-setup` (any role with the TDS tab but Procurement): a readable project of `--user` with no TDS setup ->
   `Configure TDS Repository`; checks MEP Contractor starts on Nirmaan, then types a new company in the Client box
   -> `+ Add '<name>' as a new stakeholder` (Type pre-filled Client) -> Add, which picks it in the box. It cancels
   the setup (nothing saved on the project); the stakeholder stays in the list (`db-first-setup.txt`).
"""

import argparse
import json
import re
import struct
import subprocess
import time
import zlib
from pathlib import Path

from drive import save, session, sidebar

BIN = Path(__file__).resolve().parent
DEVENV = BIN.parents[3] / "scripts" / "devenv" / "devenv.sh"

ap = argparse.ArgumentParser()
ap.add_argument("--task", required=True)
ap.add_argument("--user", required=True)
ap.add_argument("--password", required=True)
ap.add_argument("--pair-of", help="pick the projects for this user instead of --user")
ap.add_argument("--setup", action="store_true", help="also add a stakeholder and pick it in the Client box")
ap.add_argument("--first-setup", action="store_true", help="also add a stakeholder from a box on a first setup")
a = ap.parse_args()


def db(*args: str) -> str:
    run = subprocess.run([str(DEVENV), "script", a.task, str(BIN / "tds_stakeholders_db.py"), *args],
                         capture_output=True, text=True, check=True)
    return run.stdout


def png(path: Path, rgb: bytes = b"\x2a\x6f\xd0") -> None:
    """A 32x32 solid-colour PNG: a made-up logo."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + rgb * 32 for _ in range(32))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 32, 32, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def choose(page, combobox, text: str) -> None:
    """Type into a react-select and take the option named `text`."""
    combobox.click()
    combobox.fill(text)
    page.get_by_role("option", name=re.compile("^" + re.escape(text))).first.click()


line = next(x for x in db("pick", a.pair_of or a.user).splitlines() if x.startswith("PICK "))
pick = json.loads(line[5:])
if not pick:
    raise SystemExit(f"no source/target project pair for {a.pair_of or a.user}")
target, source = pick["target"], pick["source"]
print(f"target: {target['name']} ({target['project_name']}); source: {source['name']} ({source['project_name']})")



def open_tds(page, project_name: str) -> None:
    """Sidebar -> Projects -> the project -> its TDS tab. Admin and PMO find Projects under Admin Options."""
    if page.locator('[data-sidebar="menu-button"]').get_by_text("Projects", exact=True).count():
        sidebar(page, "Projects")
    else:
        sidebar(page, "Admin Options")
        page.locator('[data-sidebar="menu-sub-button"]').get_by_text("Projects", exact=True).click()
        page.wait_for_load_state("networkidle")
    page.get_by_placeholder(re.compile("search", re.I)).first.fill(project_name)
    page.get_by_role("link", name=project_name, exact=True).first.click()
    page.wait_for_url(re.compile(r"/projects/"))
    page.get_by_text("Loading data...").wait_for(state="hidden", timeout=60_000)
    page.get_by_role("button", name="TDS", exact=True).click()


with session(a.task, a.user, a.password) as (page, out):
    (out / "pick.json").write_text(json.dumps(pick, indent=2))

    # 1. The target project's TDS tab.
    open_tds(page, target["project_name"])
    page.get_by_role("button", name="Import from Other Project").wait_for(timeout=30_000)
    save(page, out, "01-tds-tab")
    edit_offered = page.get_by_role("button", name="Edit Details").count() > 0

    # 2. The Import dialog on the source project.
    page.get_by_role("button", name="Import from Other Project").click()
    dialog = page.get_by_test_id("tds-import-dialog")
    dialog.wait_for()
    choose(page, dialog.get_by_role("combobox", name="Source project"), source["project_name"])
    rows = dialog.get_by_test_id("tds-import-row")
    rows.first.wait_for(timeout=30_000)
    save(page, out, "02-import-rows")

    admin_only = dialog.locator('[data-testid="tds-import-row"][data-blocked="adminOnly"]')
    report = {"rows": rows.count(), "admin_only_greyed": admin_only.count(), "checks": []}
    for row in source["admin_only"]:
        tick = dialog.get_by_role("checkbox", name=f"Tick {row['item']} ({row['make']})")
        report["checks"].append({**row, "disabled": tick.first.is_disabled()})
    may_request_new = report["admin_only_greyed"] == 0
    if edit_offered != may_request_new:
        raise SystemExit(f"Edit Details offered={edit_offered} but Admin/PMO rows greyed={not may_request_new}")
    if not may_request_new:
        assert all(c["disabled"] for c in report["checks"]), report
        assert dialog.get_by_text("Admin/PMO only").count() == report["admin_only_greyed"], report
    else:
        assert not any(c["disabled"] for c in report["checks"]), report

    # 3. Tick: the first Admin/PMO-only row when allowed, else the first open row; add; type a BOQ Ref.
    open_rows = dialog.locator('[data-testid="tds-import-row"][data-blocked=""]')
    if may_request_new:
        row = source["admin_only"][0]
        dialog.get_by_role("checkbox", name=f"Tick {row['item']} ({row['make']})").first.click()
    elif open_rows.count():
        open_rows.first.get_by_role("checkbox").click()
    report["ticked"] = dialog.get_by_test_id("tds-import-ticked-count").inner_text()
    save(page, out, "03-ticked")
    if report["ticked"].startswith("0 "):
        assert dialog.get_by_role("button", name="Add to cart").is_disabled(), report
        report["boq_ref"] = "not walked: no row this user may import"
        dialog.get_by_role("button", name="Cancel").click()
        dialog.wait_for(state="hidden")
    else:
        dialog.get_by_role("button", name="Add to cart").click()
        dialog.wait_for(state="hidden", timeout=60_000)
        boq = page.get_by_test_id("tds-cart-boq-ref").first
        boq.wait_for()
        boq.fill("Made-up BOQ line 4.2\nsecond line of the ref")
        report["boq_ref"] = boq.input_value()
        save(page, out, "04-cart-boq-ref")
    (out / "import.json").write_text(json.dumps(report, indent=2))
    print("import:", json.dumps(report))

    # 4. Setup: add a stakeholder, pick it in the Client box, confirm.
    if a.setup:
        if not edit_offered:
            raise SystemExit("--setup asked, but Edit Details is not offered to this user")
        name = f"Walk Made-up Interiors {time.strftime('%H%M%S')}"
        logo = out / "made-up-logo.png"
        png(logo)
        page.get_by_role("button", name="Edit Details").click()
        page.get_by_role("dialog", name="Set up TDS Repository").wait_for()
        save(page, out, "05-setup-dialog")
        page.get_by_role("button", name="Add TDS Stakeholder").click()
        add = page.get_by_test_id("tds-add-stakeholder-dialog")
        add.wait_for()
        choose(page, add.get_by_role("combobox", name="Stakeholder type"), "Client")
        add.get_by_role("textbox", name="Stakeholder name").fill(name)
        add.locator('input[type="file"]').set_input_files(str(logo))
        save(page, out, "06-add-stakeholder")
        add.get_by_role("button", name="Add", exact=True).click()
        add.wait_for(state="hidden", timeout=30_000)
        choose(page, page.get_by_role("combobox", name="Client company"), name)
        save(page, out, "07-client-picked")
        page.get_by_role("button", name="Confirm").click()
        page.get_by_role("dialog", name="Set up TDS Repository").wait_for(state="hidden", timeout=60_000)
        page.get_by_text(name).first.wait_for(timeout=30_000)
        save(page, out, "08-setup-saved")
        after = db("after", target["name"], name)
        (out / "db-after.txt").write_text(after)
        print(after)

        # Replace the Client logo for this project only.
        other = out / "made-up-logo-replaced.png"
        png(other, b"\xd0\x3b\x45")
        page.get_by_role("button", name="Edit Details").click()
        setup = page.get_by_role("dialog", name="Set up TDS Repository")
        setup.wait_for()
        setup.locator('input[type="file"]').first.set_input_files(str(other))  # Client is the first box
        setup.get_by_text(other.name).wait_for()
        save(page, out, "08a-logo-replaced")
        setup.get_by_role("button", name="Confirm").click()
        setup.wait_for(state="hidden", timeout=60_000)
        save(page, out, "08b-replace-saved")
        replaced = db("after", target["name"], name)
        (out / "db-after-replace.txt").write_text(replaced)
        print(replaced)
    elif edit_offered:
        print("note: Edit Details is offered; pass --setup to walk it")

    # 5. First setup: MEP starts on Nirmaan; add a company from inside the Client box; cancel the setup.
    if a.first_setup:
        unset = json.loads(next(x for x in db("unset", a.user).splitlines() if x.startswith("UNSET "))[6:])
        if not unset:
            raise SystemExit(f"no project of {a.user} without a TDS setup")
        print(f"first setup on: {unset['name']} ({unset['project_name']})")
        open_tds(page, unset["project_name"])
        page.get_by_role("button", name="Configure TDS Repository").click()
        setup = page.get_by_role("dialog", name="Set up TDS Repository")
        setup.wait_for()
        page.get_by_test_id("tds-setup-box-MEP Contractor").get_by_text("Nirmaan", exact=True).wait_for(timeout=30_000)
        save(page, out, "09-first-setup-mep-nirmaan")
        name = f"Walk Made-up Consultants {time.strftime('%H%M%S')}"
        logo = out / "made-up-logo-2.png"
        png(logo)
        client = page.get_by_role("combobox", name="Client company")
        client.click()
        client.fill(name)
        page.get_by_role("option", name=f"+ Add '{name}' as a new stakeholder").click()
        add = page.get_by_test_id("tds-add-stakeholder-dialog")
        add.wait_for()
        add.get_by_text("Client", exact=True).wait_for()
        assert add.get_by_role("textbox", name="Stakeholder name").input_value() == name
        add.locator('input[type="file"]').set_input_files(str(logo))
        save(page, out, "10-add-from-box")
        add.get_by_role("button", name="Add", exact=True).click()
        add.wait_for(state="hidden", timeout=30_000)
        page.get_by_test_id("tds-setup-box-Client").get_by_text(name, exact=True).wait_for(timeout=30_000)
        save(page, out, "11-picked-in-box")
        setup.get_by_role("button", name="Cancel").click()
        setup.wait_for(state="hidden")
        first = db("after", unset["name"], name)
        (out / "db-first-setup.txt").write_text(first)
        print(first)
    print(f"evidence: {out}")
