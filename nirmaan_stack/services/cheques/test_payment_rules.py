# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Pure: which payments a cheque may pay, and a Work Order cheque's amount and tax (ADR-0035 Amendment D).

A PO or Work Order payment may be paid by cheque. A Work Order cheque is written for what the request leaves
the vendor after TDS (rule 1, `wo_cheque_amount_problem`), and approval withholds what the cheque left off the
request (rule 2, `tds_left_off_cheque`), so the payment, the cheque and the bank line agree.

No database. Run with `devenv.sh unit nirmaan_stack.services.cheques.test_payment_rules`.
"""

import unittest

from nirmaan_stack.services.cheques.payment_rules import (
    WO_CHEQUE_AMOUNT_TOLERANCE,
    cheque_mode_problem,
    payment_term_cheque_problem,
    tds_left_off_cheque,
    wo_cheque_amount_problem,
)


class TestWhichPaymentsAChequeMayPay(unittest.TestCase):
    def test_a_po_and_a_work_order_payment_may_be_paid_by_cheque(self):
        self.assertIsNone(cheque_mode_problem("Procurement Orders"))
        self.assertIsNone(cheque_mode_problem("Service Requests"))

    def test_anything_else_is_refused(self):
        self.assertEqual(cheque_mode_problem("Project Expenses"), "Only a PO or Work Order payment can be paid by cheque.")
        self.assertIsNotNone(cheque_mode_problem(None))


class TestThePoTermRequestTakesNoWorkOrderCheque(unittest.TestCase):
    """The PO page's term request (`create_project_payment`) skips Rule 1, so it takes no Work Order cheque."""

    def test_a_po_cheque_and_online_on_either_are_taken(self):
        self.assertIsNone(payment_term_cheque_problem("Procurement Orders", is_cheque=True))
        self.assertIsNone(payment_term_cheque_problem("Procurement Orders", is_cheque=False))
        self.assertIsNone(payment_term_cheque_problem("Service Requests", is_cheque=False))

    def test_a_work_order_cheque_is_sent_to_the_work_order_page(self):
        self.assertEqual(
            payment_term_cheque_problem("Service Requests", is_cheque=True),
            "A Work Order cheque is requested from the Work Order page, where the cheque is checked "
            "against the TDS.",
        )


class TestRuleOneTheChequeMatchesWhatTheVendorGets(unittest.TestCase):
    def test_the_net_after_tds_passes(self):
        # ₹30,000 at 2% leaves the vendor ₹29,400.
        self.assertIsNone(wo_cheque_amount_problem(29400, 29400))

    def test_within_two_rupees_passes_and_beyond_is_refused(self):
        self.assertEqual(WO_CHEQUE_AMOUNT_TOLERANCE, 2.0)  # the dialog's `paymentMode.ts` AMOUNT_TOLERANCE
        self.assertIsNone(wo_cheque_amount_problem(29402, 29400))
        self.assertIsNone(wo_cheque_amount_problem(29398, 29400))
        self.assertIsNotNone(wo_cheque_amount_problem(29402.01, 29400))
        self.assertIsNotNone(wo_cheque_amount_problem(29397.99, 29400))

    def test_a_cheque_for_the_gross_is_refused_naming_both_figures(self):
        self.assertEqual(
            wo_cheque_amount_problem(30000, 29400),
            "Write this Work Order's cheque for ₹29,400, what the request leaves the vendor after TDS. "
            "The cheque says ₹30,000.",
        )

    def test_a_whole_amount_cheque_must_be_the_request_exactly(self):
        # G9: Company chosen (or a Misc / Transport Work Order): the cheque is the whole ₹30,000, to the rupee,
        # so the payment approval keeps whole and the bank line agree.
        self.assertIsNone(wo_cheque_amount_problem(30000, 30000, whole=True))
        self.assertEqual(
            wo_cheque_amount_problem(29999, 30000, whole=True),
            "Write this Work Order's cheque for ₹30,000, the whole amount requested. The cheque says ₹29,999.",
        )
        self.assertIsNotNone(wo_cheque_amount_problem(30001, 30000, whole=True))

    def test_paise_are_shown_when_the_net_has_them(self):
        # ₹30,025 at 2% leaves ₹29,424.50.
        self.assertIn("₹29,424.50", wo_cheque_amount_problem(30025, 29424.5))
        self.assertIsNone(wo_cheque_amount_problem(29425, 29424.5))


class TestRuleTwoTheTaxIsWhatTheChequeLeftOff(unittest.TestCase):
    def test_the_difference_at_the_rate_it_works_out_to(self):
        self.assertEqual(tds_left_off_cheque(30000, 29400), (600.0, 2.0))
        self.assertEqual(tds_left_off_cheque(30000, 29700), (300.0, 1.0))

    def test_a_whole_rupee_cheque_withholds_exactly_what_it_left_off(self):
        self.assertEqual(tds_left_off_cheque(30000, 29401), (599.0, 2.0))
        self.assertEqual(tds_left_off_cheque(30025, 29425), (600.0, 2.0))

    def test_a_cheque_for_the_whole_request_leaves_nothing_off(self):
        # Company-borne, no rate at the request, or a GST payment: the payment stays whole.
        self.assertIsNone(tds_left_off_cheque(30000, 30000))
        self.assertIsNone(tds_left_off_cheque(30000, 30001))

    def test_a_gap_within_the_two_rupees_the_request_allows_is_the_whole_request(self):
        # A ₹29,999 cheque on a ₹30,000 request is the whole request, never ₹1 of vendor TDS (review #4).
        self.assertIsNone(tds_left_off_cheque(30000, 29999))
        self.assertIsNone(tds_left_off_cheque(30000, 30000 - WO_CHEQUE_AMOUNT_TOLERANCE))
        self.assertEqual(tds_left_off_cheque(30000, 29997.99), (2.01, 0.01))

    def test_bad_figures_withhold_nothing(self):
        self.assertIsNone(tds_left_off_cheque(30000, 0))
        self.assertIsNone(tds_left_off_cheque(0, 0))
        self.assertIsNone(tds_left_off_cheque(-5000, -4900))



if __name__ == "__main__":
    unittest.main()
