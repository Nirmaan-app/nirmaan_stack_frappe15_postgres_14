# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""`tds_stakeholders.plan_stakeholders`: which companies the seed puts in the TDS Stakeholders list, read from
every project's TDS setup. Pure: no site. Every name here is made up.

Run: DEVENV unit nirmaan_stack.services.test_tds_stakeholders
"""

import unittest

from nirmaan_stack.services.tds_stakeholders import Usage, fold_stakeholder_name, plan_stakeholders

TEST_PROJECT = "TestCity-PROJ-00001"


def use(project, role, name, logo=None):
    return Usage(project=project, role=role, name=name, logo=logo)


class TestPlanStakeholders(unittest.TestCase):
    def test_names_are_folded_ignoring_capitals_and_extra_spaces_only(self):
        self.assertEqual(fold_stakeholder_name("  Made-up   BUILDERS "), "made-up builders")
        self.assertNotEqual(fold_stakeholder_name("Made-up Builders"), fold_stakeholder_name("Madeup Builders"))

    def test_skips_na_blanks_and_the_test_project(self):
        plan = plan_stakeholders(
            [
                use("P-3", "Client", "NA"),
                use("P-3", "Architect", " na "),
                use("P-3", "Consultant", "  "),
                use(TEST_PROJECT, "Client", "Made-up Test Client"),
                use("P-2", "Client", "Made-up Builders"),
            ],
            skip_projects=(TEST_PROJECT,),
        )
        self.assertEqual([c.name for c in plan.companies], ["Made-up Builders"])
        self.assertEqual(
            sorted((s.project, s.reason) for s in plan.skipped),
            [("P-3", "NA"), ("P-3", "NA"), ("P-3", "blank"), (TEST_PROJECT, "test project")],
        )

    def test_names_stay_as_typed_and_only_case_and_space_twins_collapse(self):
        plan = plan_stakeholders([
            use("P-4", "Client", "made-up  builders"),
            use("P-3", "Client", "Made-up Builders"),
            use("P-2", "Client", "Made-up Builders"),
            use("P-1", "Client", "Made-up Bilders"),
        ])
        self.assertEqual(sorted(c.name for c in plan.companies), ["Made-up Bilders", "Made-up Builders"])

    def test_a_spelling_tie_goes_to_the_newest_projects(self):
        plan = plan_stakeholders([use("P-2", "Client", "MADE-UP Glass"), use("P-1", "Client", "Made-up Glass")])
        self.assertEqual([c.name for c in plan.companies], ["MADE-UP Glass"])

    def test_the_type_is_the_role_used_most_and_a_tie_goes_to_the_newest_project(self):
        plan = plan_stakeholders([
            use("P-3", "Architect", "Made-up Designs"),
            use("P-2", "Consultant", "Made-up Designs"),
            use("P-1", "Consultant", "Made-up Designs"),
            use("P-2", "GC Contractor", "Made-up Works"),
            use("P-1", "Client", "Made-up Works"),
        ])
        types = {c.name: c.type for c in plan.companies}
        self.assertEqual(types, {"Made-up Designs": "Consultant", "Made-up Works": "GC Contractor"})

    def test_the_types_are_every_role_used_once_each_in_the_setup_dialogs_order(self):
        # Several Types per company (owner, 2026-12-04): every box the name was typed in, even once.
        plan = plan_stakeholders([
            use("P-3", "GC Contractor", "Made-up Designs"),
            use("P-2", "Consultant", "Made-up Designs"),
            use("P-1", "Consultant", "made-up designs"),
            use("P-1", "Client", "Made-up Works"),
        ])
        types = {c.name: c.types for c in plan.companies}
        self.assertEqual(types, {"Made-up Designs": ["Consultant", "GC Contractor"], "Made-up Works": ["Client"]})

    def test_the_logo_is_the_newest_projects_that_has_one_in_any_role(self):
        plan = plan_stakeholders([
            use("P-3", "Client", "Made-up Builders"),
            use("P-2", "Architect", "made-up builders", logo="/logo-p2.png"),
            use("P-1", "Client", "Made-up Builders", logo="/logo-p1.png"),
        ])
        [company] = plan.companies
        self.assertEqual((company.logo, company.logo_project), ("/logo-p2.png", "P-2"))

    def test_each_company_lists_its_source_projects_and_roles(self):
        plan = plan_stakeholders([
            use("P-2", "Client", "Made-up Builders"),
            use("P-1", "GC Contractor", "made-up builders"),
        ])
        [company] = plan.companies
        self.assertEqual(company.sources, [("P-2", "Client"), ("P-1", "GC Contractor")])
        self.assertIsNone(company.logo)
