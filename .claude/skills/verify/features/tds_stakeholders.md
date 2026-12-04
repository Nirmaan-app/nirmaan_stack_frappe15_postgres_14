# TDS Stakeholders and Import TDS from Other Project

"TDS" here is Technical Data Sheets, not tax. On a project's `TDS` tab:

- **Import TDS from Other Project** copies rows of another project's TDS list into the Create New Request cart as
  new requests. A New Make or Project Custom row brings a copy of its datasheet. Only Admin, Developer and PMO
  Executive may import those; every other role sees them greyed `Admin/PMO only`. Nothing is saved until the cart
  is sent.
- **TDS Stakeholders** is the shared list of companies the six setup boxes (Client, Project Manager, Architect,
  Consultant, GC Contractor, MEP Contractor) pick from. `Add TDS Stakeholder` adds one; picking one copies its logo
  into the project. Domain rules: `.claude/context/domain/tds.md`.

## Sub-features

- `tds-import` the Import dialog: source project, its rows with their verdicts, `Tick all`, `Add to cart`.
- `tds-import-roles` Admin/PMO-only rows: tickable for Admin and PMO Executive, greyed with a disabled tick for others.
- `tds-boq-ref` the cart's BOQ Ref is a multi-line text box (up to 500 characters).
- `tds-setup-pick` each setup box picks a company from the list (its own Type first); a typed name already in the
  list is offered only as that company, never as "+ Add".
- `tds-add-stakeholder` `Add TDS Stakeholder` (top right of the setup dialog, or "+ Add '…'" in a box): Type, Name,
  optional Logo. Admin, Developer and PMO Executive reach it (only they see `Edit Details`).
- `tds-logo-copy` Confirm copies a picked company's logo into a new File of the project's setting.

## How to get to it (user POV)

- Project Manager: sidebar `Projects` -> search the project -> its name link -> the `TDS` tab button.
- Admin, PMO Executive: sidebar `Admin Options` -> `Projects`, then the same.
- `Import from Other Project` sits beside `Create New Request` above the TDS tables, and inside the request form.
- `Edit Details` (a set-up project) or the set-up button (a new one) opens the setup dialog.

## Driving it with drive.py

- **Whole walk, per user.** `python3 BIN/walk_tds_stakeholders.py --task <env> --user <email> --password <pw>
  [--pair-of <email>] [--setup]`. Find the non-PMO user first:
  `DEVENV script <env> BIN/tds_stakeholders_db.py find "Nirmaan Project Manager Profile"` prints a PM whose
  projects hold a source with Admin/PMO-only rows and a set-up target. Walk that PM with `--first-setup` (it
  checks the greyed rows and that `Edit Details` is absent, then on a project of theirs with no setup checks MEP
  Contractor starts on Nirmaan and adds a company through the Client box's "+ Add '…'", and cancels), then Admin
  and PMO with `--pair-of <that PM> --setup` (add from the top right, pick, Confirm, then `Replace Logo` on the
  Client box for that project only).
- **Selectors.** Import dialog: `data-testid="tds-import-dialog"`; its rows `tds-import-row` carry `data-blocked`
  (`adminOnly`, `inCart`, `onProject`, …, empty when importable); ticks are checkboxes named
  `Tick <item> (<make>)`; the source picker is the combobox `Source project`, which lists only projects with a
  TDS setup (Project TDS Setting), by name. Cart BOQ Ref:
  `data-testid="tds-cart-boq-ref"`. Setup boxes: combobox `<Type> company`; the add dialog
  `data-testid="tds-add-stakeholder-dialog"` with combobox `Stakeholder type` and textbox `Stakeholder name`.
- **Pick an option by its start.** A box's options read `<company> <Type tag>`: match `^<company>`.
- **DB proof.** `BIN/tds_stakeholders_db.py after <target project> <stakeholder name>` prints the stakeholder, its
  logo File, the setting's Client box and the File behind its logo (a different File from the stakeholder's).

## Gotchas

- Most source projects' rows are from before August 2026 (old ids) and are not listed: the dialog says how many.
- Locally, Frappe stores identical bytes once, so a copied logo shows the same `/private/files/…` URL as its source;
  the copy is a separate File row. On the bucket each copy has its own key.
- The setup dialog's title `Set up TDS Repository` is also the page card's heading: wait on the `dialog` role.
- The walk adds a company named `Walk Made-up Interiors <time>` and sets it as the target's Client on the env DB.
