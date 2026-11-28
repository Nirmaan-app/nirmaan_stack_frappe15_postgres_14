"""Merged rows through a template (spec #1773, ticket #1779), the BoQ wizard's API end to end.

A committed BoQ parsed from the shared fixture workbook `synthetic_merged_items.xlsx` (layout in
services/boq_parser/tests/fixtures/merged_items.py) seeds the master template; a BoQ is created
from that template and committed. Expected marks are the workbook's layout (`MERGED_ROWS`),
never a run of the code.
"""
from unittest.mock import patch

import frappe

from nirmaan_stack.api.boq.wizard import commit_pipeline
from nirmaan_stack.api.boq.wizard.create_from_template import _clone_worker
from nirmaan_stack.api.boq.wizard.parse_run import _fetch_boq_file_to_tempfile
from nirmaan_stack.api.boq.wizard import template_materialize
from nirmaan_stack.api.boq.wizard.test_merged_rows import _ParsedFixture
from nirmaan_stack.services.boq_category.persist import merged_into_row_by_node
from nirmaan_stack.services.boq_fixture_teardown import purge_boq
from nirmaan_stack.services.boq_parser.tests.fixtures import merged_items as fx

_MERGED = fx.MERGED_ROWS


def template_purge_scopes(template):
    """The purge scopes of a test's own master template (rows, sheets, the template), each run on its own by
    `run_purge_scopes`. Shared by every merged-rows fixture that makes a template."""
    return (
        ("template rows", lambda: template and frappe.db.delete("BoQ Template Row", {"template": template})),
        ("template sheets", lambda: template and frappe.db.delete(
            "BoQ Template Sheet", {"parent": template, "parenttype": "BoQ Template"})),
        ("template", lambda: template and frappe.db.delete("BoQ Template", {"name": template})),
    )


def run_purge_scopes(scopes) -> list[str]:
    """CODING_STANDARDS § Writing tests: roll back first, then each scope on its own, committed; returns the
    failures for the caller to report, never swallowed."""
    frappe.db.rollback()
    failures = []
    for label, purge in scopes:
        try:
            purge()
            frappe.db.commit()
        except Exception as exc:  # noqa: BLE001 -- returned to the caller, which raises on any
            frappe.db.rollback()
            failures.append(f"{label}: {exc!r}")
    return failures


def _commit(boq_name):
    draft = frappe.get_all("BoQ Sheet Draft", filters={"parent": boq_name}, pluck="name")[0]
    frappe.db.set_value("BoQ Sheet Draft", draft, "wizard_status", "Finalized")
    frappe.db.commit()
    # The commit's fetch reads S3 only, so it is swapped for the parse's, which copies a local
    # path to a tempfile (a template BoQ fetches nothing).
    with patch.object(commit_pipeline, "_fetch_boq_file_to_tempfile",
                      side_effect=_fetch_boq_file_to_tempfile):
        return commit_pipeline.commit_boq(boq_name, [fx.SHEET_NAME])


class TestMergedRowsThroughATemplate(_ParsedFixture):

    @classmethod
    def setUpClass(cls):
        cls.created = cls.template = None  # read by _purge, which runs even when setUpClass fails
        super().setUpClass()
        frappe.db.set_value("BOQs", cls.boq_name, "is_template_source", 1)
        frappe.db.commit()
        cls.seed_commit = _commit(cls.boq_name)
        cls.template = cls._materialize()["template"]

        shell = frappe.new_doc("BOQs")
        shell.project = cls.project
        shell.boq_name = f"From template {frappe.generate_hash(length=6)}"
        shell.origin = "template"
        shell.source_template = cls.template
        shell.tax_treatment = "Pre-tax"
        shell.wizard_state = "Parsed"
        shell.insert(ignore_permissions=True)
        frappe.db.commit()
        cls.created = shell.name
        cls.clone_result = _clone_worker(cls.created, cls.template, [fx.SHEET_NAME])
        frappe.db.commit()
        cls.created_commit = _commit(cls.created)

    @classmethod
    def _purge(cls):
        failures = run_purge_scopes((
            ("created boq", lambda: cls.created and purge_boq(cls.created)),
            *template_purge_scopes(cls.template),
        ))
        super()._purge()
        if failures:
            raise AssertionError(f"clean-up of the template test left records: {failures}")

    @classmethod
    def _materialize(cls):
        """Seed the test's OWN master. There is one master per site and materialize replaces it
        in place, so the site's real master is hidden from the seed rather than overwritten
        (CODING_STANDARDS § Writing tests: never overwrite site-wide state)."""
        own = {"name": cls.template, "is_active": 0} if cls.template else None
        with patch.object(template_materialize, "_existing_master", return_value=own):
            return template_materialize.set_as_master_template(seed_boq=cls.boq_name)

    def test_a_merged_row_whose_top_row_the_seed_excludes_becomes_an_ordinary_row(self):
        # Excel row 7 tops row 8 (fixture layout); a seed that leaves row 7 out of its commit
        # set leaves row 8 with no top row in the template.
        top = {"boq": self.boq_name, "sheet_name": fx.SHEET_NAME, "source_row_number": 7}
        frappe.db.set_value("BoQ Review Row", top, "is_excluded", 1)
        try:
            self._materialize()
            expected = {row: t for row, t in _MERGED.items() if t != 7}
            self.assertEqual(self._template_marks(), expected)
            self.assertEqual(frappe.db.get_value(
                "BoQ Template Row",
                {"template": self.template, "sheet_name": fx.SHEET_NAME, "source_row_number": 8},
                "merged_into_row"), 0)
        finally:
            frappe.db.set_value("BoQ Review Row", top, "is_excluded", 0)
            self._materialize()

    def _template_marks(self):
        rows = frappe.get_all(
            "BoQ Template Row",
            filters={"template": self.template, "sheet_name": fx.SHEET_NAME},
            fields=["source_row_number", "merged_into_row"],
        )
        return {r.source_row_number: r.merged_into_row for r in rows if r.merged_into_row}

    def test_a_template_made_from_a_committed_boq_with_merged_rows_keeps_their_marks(self):
        self.assertEqual(self.seed_commit["failed"], [])
        self.assertEqual(self._template_marks(), _MERGED)

    def test_a_boq_created_from_that_template_has_the_same_rows_locked(self):
        self.assertEqual(self.clone_result["status"], "success")
        self.assertEqual(self.created_commit["failed"], [])
        nodes = frappe.get_all(
            "BOQ Nodes",
            filters={"boq": self.created, "is_current": 1},
            fields=["name", "source_row_number"],
        )
        row_by_node = {n.name: n.source_row_number for n in nodes}
        locked = {row_by_node[name]: top
                  for name, top in merged_into_row_by_node(row_by_node).items()}
        self.assertEqual(locked, _MERGED)
