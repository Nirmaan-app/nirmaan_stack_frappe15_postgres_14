# ADR 0056 — A project copies a TDS Stakeholder it picks; it never links to it

**Status:** Accepted · 2026-12-04 (owner; the TDS Stakeholders plan's 3 Dec revision, D1–D7 and BR-1.1–1.10,
approved the same day).

A project's TDS setup (`Project TDS Setting`) holds six companies (Client, Project Manager, Architect, Consultant,
GC Contractor, MEP Contractor), each a name and a logo. Three readers print them: the TDS export PDF, Handover
Documents' header logos and the Commission Report. The shared list `TDS Stakeholders` lets a setup box pick a company
instead of typing it, so the same company was no longer re-typed and re-uploaded on every project.

We decided:

1. **A pick is a copy.** Picking a stakeholder copies its Name into the setup's name field, and makes a **new File**
   with the logo's bytes (its own storage key), attached to that setup's logo field
   (`api/tds/stakeholders.copy_stakeholder_logo`, through `services/stored_files.copy_file`). `Project TDS Setting`
   gets no Link field, so its three readers stay unchanged.
2. **The list never reaches a set-up project.** Editing a stakeholder's name or logo, or deleting it, changes no
   project already set up; only later picks see the change. A project's own logo is replaced in that project's TDS
   setup edit, for that project only.
3. **Delete is allowed at any time.** No project shares the stakeholder's File, so deleting it removes only the
   stakeholder's own records. Images are never deleted from cloud storage ("Delete file from cloud" is off), and a
   project's logo URL keeps working. The app tracks no "used by" list.
4. **Who:** every role that can open TDS setup reads the list and adds to it; editing and deleting are Admin's, in the
   Frappe desk, and the Software Developer's with it (ADR-0055: allowed wherever Admin is), enforced per record by
   `integrations/controllers/tds_stakeholders.has_permission`.
5. **The seed copies too.** `patches/v3_0/seed_tds_stakeholders` builds the list once from existing setups, names
   exactly as typed, each logo a new copy; no setup is changed.

**Not chosen:** a Link from each setup box to the stakeholder (every reader would change, and a later edit would
reprint old projects' documents); a shared File between list and project (deleting either File's record would delete
the other's image wherever cloud delete is on, so delete would have to be blocked once used).

**Consequences:** a correction to a company (a typo, a new logo) reaches only projects that pick it afterwards; old
projects are fixed one by one in their own setup edit. Each pick stores one more small image. Import TDS from Other
Project follows the same rule for a New Make or Project Custom row's datasheet (`api/tds/import_rows.copy_row_datasheet`).
