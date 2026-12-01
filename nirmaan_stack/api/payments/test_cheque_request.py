# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Request Payment in Cheque mode makes a one-line Cheque (#1414, spec #1407).

Drives the two live request endpoints the way the dialogs do -- the PO page's payment-term request
(`create_project_payment`) and the Work Order page's request (`create_payment_request_for_service`)
-- and reads back what a user sees: the payment (its Cheque link, number, date, status, TDS) and the
Cheque (made from the PO/WO page, one line for that payment; Pending until the payment is approved,
then Issued with its issue date, #1479), or the refusal and that nothing was created.

⚠️ RUNS AGAINST THE ENV DATABASE (the endpoints commit). Projects, vendors, Work Orders and payments
come from `TaxedWorkOrderFixture`; POs are planted and purged here; every Cheque carries a TESTCHQ
number and is purged by `ChequeFixture`. A Work Order request is raised as a Procurement Executive made and
removed here, as on the Work Order page: the Administrator holds L1 (`approval_raiser`), so a ₹15k-50k request
of theirs is born Approved and never waits for the approval these tests drive.
"""

import json
from datetime import datetime
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, nowdate

from nirmaan_stack.api.cheques.cheque_fixture import ChequeFixture
from nirmaan_stack.api.cheques.find_cheque import find_cheque
from nirmaan_stack.api.outflow_import.review import match_batch
from nirmaan_stack.api.outflow_import.test_review import _stage_icici_statement
from nirmaan_stack.api.payments import bulk_actions
from nirmaan_stack.api.payments.cheque_approval import get_cheque_approval
from nirmaan_stack.api.payments.project_payments import (
    ceo_approve_payment,
    create_payment_request_for_service,
    create_project_payment,
    move_cheque_payment_to_reconciliation,
)
from nirmaan_stack.api.payments.taxed_work_order_fixture import TaxedWorkOrderFixture
from nirmaan_stack.constants.authorized_users import CEO_AUTHORIZED_USER
from nirmaan_stack.services import payment_tds
from nirmaan_stack.services.cheques import bank_import
from nirmaan_stack.services.cheques.status import cancel
from nirmaan_stack.services.cheques.writer import DuplicateChequeError
from nirmaan_stack.services.tds_forecast import payment_forecasts, waiting_payment_forecasts

U = "Administrator"
PAYMENT = "Project Payments"
SR = "Service Requests"
PO = "Procurement Orders"
TERMS = "PO Payment Terms"
RECON = "Reconciliation Pending"
PHOTO = "https://storage.example.invalid/private/files/cheque-request-test.jpg"
CONTROLLER = "nirmaan_stack.integrations.controllers.project_payments"
PROCUREMENT = "Nirmaan Procurement Executive"


class TestChequeRequest(FrappeTestCase):
    def setUp(self):
        frappe.set_user(U)
        self.fx = TaxedWorkOrderFixture.attach(self)
        self.cheques = ChequeFixture.attach(self)
        self.project = self.fx.project()
        self.vendor = self.fx.vendor(2.0)
        self.sr = self.fx.service_request(self.project, self.vendor)
        self.po = self._po()
        self.requester = self._procurement_user()
        frappe.db.commit()  # a refusal below rolls back; the planted rows must outlive it
        # The admin note reaches every real admin, and a push reaches real phones: keep both off.
        # The in-app notifications (and their commits, which the withdraw test relies on) still run.
        for target in ("_notify_admins_auto_approved", "PrNotification"):
            quiet = patch(f"{CONTROLLER}.{target}")
            quiet.start()
            self.addCleanup(quiet.stop)

    def tearDown(self):
        frappe.set_user(U)

    # -- planting -------------------------------------------------------------------------------
    def _procurement_user(self):
        """A Procurement Executive, who holds no approval: their request waits for L1 or the CEO."""
        email = f"test-wo-cheque-{frappe.generate_hash(length=6)}@example.com"
        frappe.get_doc({
            "doctype": "User", "email": email, "first_name": "WO Cheque Requester", "send_welcome_email": 0,
            "roles": [{"role": PROCUREMENT}],
        }).insert(ignore_permissions=True)
        self.addCleanup(self._drop_user, email)
        return email

    @staticmethod
    def _drop_user(email):
        """The User (through `delete_doc`, which drops its roles and cache), then its permissions and Contact,
        each in its own transaction (`ChequeFixture.purge_rows`); a failed step is reported, never swallowed."""
        frappe.set_user(U)
        frappe.db.rollback()
        try:
            frappe.delete_doc("User", email, force=True, ignore_permissions=True)
            frappe.db.commit()
        except Exception as e:  # report after the rest have run: a stranded row is permanent dev data
            frappe.db.rollback()
            failed = e
        else:
            failed = None
        contacts = frappe.get_all("Contact", {"email_id": email}, pluck="name") or ["-"]
        ChequeFixture.purge_rows(
            [("User Permission", {"user": email})]
            + [(child, {"parenttype": "Contact", "parent": ["in", contacts]})
               for child in ("Contact Email", "Contact Phone", "Dynamic Link")]
            + [("Contact", {"name": ["in", contacts]})],
            what="Test user purge",
        )
        if failed:
            raise AssertionError(f"Test user purge failed: User: {failed}")

    def _po(self):
        """A bare PO worth 1 crore. `Delivered`, so `procurement_orders.on_update` takes none of its
        status branches."""
        name = self.fx._name("PO")
        frappe.db.sql(
            """INSERT INTO "tabProcurement Orders" (name, creation, modified, modified_by, owner,
                   docstatus, idx, project, vendor, total_amount, amount, tax_amount, amount_paid, status)
               VALUES (%s, NOW(), NOW(), %s, %s, 0, 0, %s, %s, 10000000, 10000000, 0, 0, 'Delivered')""",
            (name, U, U, self.project, self.vendor),
        )
        # Runs before the fixture's own purge (cleanups are LIFO).
        self.addCleanup(ChequeFixture.purge_rows, [
            (TERMS, {"parent": name}),
            ("Version", {"ref_doctype": PO, "docname": name}),
            (PO, {"name": name}),
        ])
        return name

    def _term(self, amount):
        """A payment term of the PO, at Created, that nothing has requested yet."""
        name = frappe.generate_hash(length=10)
        frappe.db.sql(
            """INSERT INTO "tabPO Payment Terms" (name, creation, modified, modified_by, owner, docstatus,
                   idx, vendor, project, payment_type, label, percentage, amount, term_status,
                   parent, parentfield, parenttype)
               VALUES (%s, NOW(), NOW(), %s, %s, 0, 1, %s, %s, 'Delivery against Payment', 'Test term',
                       10, %s, 'Created', %s, 'payment_terms', %s)""",
            (name, U, U, self.vendor, self.project, flt(amount), self.po, PO),
        )
        frappe.db.commit()
        return name

    def _cheque_fields(self, amount, **overrides):
        """What the dialog sends in Cheque mode: the cheque as read off its photo."""
        fields = {
            "mode_of_payment": "Cheque",
            "bank": "ICICI Bank",
            "cheque_no": self.cheques.number(),
            "cheque_date": nowdate(),
            "cheque_amount": amount,
            "cheque_attachment": PHOTO,
        }
        fields.update(overrides)
        return fields

    # -- driving --------------------------------------------------------------------------------
    def _request_wo(self, amount, raiser=None, **fields):
        """Request Payment on the Work Order page, raised by the requester (or `raiser`)."""
        frappe.set_user(raiser or self.requester)
        try:
            out = json.loads(create_payment_request_for_service(json.dumps({
                "doctype": SR, "docname": self.sr, "amount": amount, **fields,
            })))
        finally:
            frappe.set_user(U)
        if out.get("cheque"):
            self.cheques.track(out["cheque"])
        return out

    def _request_po(self, term, amount, **fields):
        out = create_project_payment(
            doctype=PO, docname=self.po, vendor=self.vendor, amount=amount, project=self.project,
            ptname=term, **fields,
        )
        if out.get("cheque"):
            self.cheques.track(out["cheque"])
        return out

    # -- reading --------------------------------------------------------------------------------
    def _payment(self, name):
        return frappe.db.get_value(
            PAYMENT, name, ["status", "amount", "mode_of_payment", "cheque", "cheque_no", "cheque_date"], as_dict=True
        )

    def _tds(self, name):
        return [flt(d) for d in frappe.get_all(payment_tds.TDS_DOCTYPE, filters={"project_payment": name}, pluck="tds_amount")]

    def _cheque(self, name):
        return frappe.get_doc("Cheques", name)

    def _payments_of(self, doctype, docname):
        return frappe.get_all(PAYMENT, filters={"document_type": doctype, "document_name": docname}, pluck="name")

    def _issued(self, cheque):
        """`(status, issue date, history moves)` of a Cheque, as the Tracker shows them."""
        doc = self._cheque(cheque)
        issue_date = str(doc.issue_date) if doc.issue_date else None
        return doc.status, issue_date, [(h.from_status, h.to_status) for h in doc.status_history]

    def _assert_one_line_cheque(self, cheque, payment, *, record, amount, status):
        doc = self._cheque(cheque)
        self.assertEqual(doc.status, status)
        self.assertEqual(doc.made_from, "PO/WO Page")
        self.assertEqual(doc.vendor, self.vendor)
        self.assertFalse(doc.payee_name)
        self.assertEqual(doc.attachment, PHOTO)
        self.assertEqual(flt(doc.amount), amount)
        self.assertEqual(
            [(l.line_type, l.project, l.record_doctype, l.record_name, l.payment_doctype, l.payment_name, flt(l.amount))
             for l in doc.lines],
            [("PO/WO Payment", self.project, record[0], record[1], PAYMENT, payment, amount)],
        )
        pay = self._payment(payment)
        self.assertEqual((pay.mode_of_payment, pay.cheque, pay.cheque_no, str(pay.cheque_date)),
                         ("Cheque", cheque, doc.cheque_no, str(doc.cheque_date)))

    # -- the Work Order page (ADR-0035 Amendment D: cheques again, TDS from the cheque) --------------
    def _l1_approve(self, name):
        """What the browser does for an L1 approval in the 15k-50k band: `updateDoc` to Approved, then the
        whitelisted move on to Reconciliation Pending (`move_cheque_payment_to_reconciliation`)."""
        doc = frappe.get_doc(PAYMENT, name)
        doc.update({"status": "Approved", "approval_date": nowdate()})
        doc.save()
        frappe.db.commit()
        self.assertEqual(move_cheque_payment_to_reconciliation(name), {"moved": True})

    def _deductions(self, name):
        """`[(tds_amount, tds_percentage, borne_by)]` of a payment, as the TDS register shows them."""
        return [
            (flt(d.tds_amount), flt(d.tds_percentage), d.borne_by)
            for d in frappe.get_all(payment_tds.TDS_DOCTYPE, filters={"project_payment": name},
                                    fields=["tds_amount", "tds_percentage", "borne_by"])
        ]

    def _line_amount(self, cheque):
        [line] = self._cheque(cheque).lines
        return flt(line.amount)

    def test_a_wo_cheque_is_written_for_the_amount_after_tds_and_paid_net(self):
        """₹30,000 at 2%: the cheque is ₹29,400; L1 approves, ₹600 is withheld, the payment is the cheque."""
        out = self._request_wo(30000, **self._cheque_fields(29400))
        self.assertEqual((self._payment(out["name"]).status, flt(self._payment(out["name"]).amount)), ("Requested", 30000.0))
        self.assertEqual(self._line_amount(out["cheque"]), 29400.0)
        self.assertEqual(self._tds(out["name"]), [])

        self._l1_approve(out["name"])
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount), pay.mode_of_payment, pay.cheque), (RECON, 29400.0, "Cheque", out["cheque"]))
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_VENDOR)])
        self.assertEqual(self._issued(out["cheque"])[0], "Issued")

    def test_the_approve_dialog_shows_the_request_and_the_tds_the_cheque_left_off(self):
        """The approve dialog's line (`get_cheque_approval`): ₹29,400 on a ₹30,000 request, ₹600 TDS at 2%."""
        out = self._request_wo(30000, **self._cheque_fields(29400))
        [line] = get_cheque_approval(out["name"])["lines"]
        self.assertEqual((line["payment"], flt(line["amount"])), (out["name"], 29400.0))
        self.assertEqual(
            line["tds_from_cheque"],
            {"requested": 30000.0, "tds": 600.0, "rate": 2.0, "borne_by": payment_tds.BORNE_BY_VENDOR},
        )

    def test_a_wo_cheque_for_the_wrong_amount_is_refused_and_nothing_is_created(self):
        """Rule 1: a cheque written for the gross (₹30,000) instead of ₹29,400 never gets in."""
        fields = self._cheque_fields(30000)
        with self.assertRaisesRegex(
            frappe.ValidationError, "Write this Work Order's cheque for ₹29,400, .* The cheque says ₹30,000."
        ):
            self._request_wo(30000, **fields)
        frappe.db.rollback()
        self.assertEqual(self._payments_of(SR, self.sr), [])
        self.assertEqual(frappe.get_all("Cheques", filters={"cheque_no": fields["cheque_no"]}, pluck="name"), [])

    def test_a_wo_cheque_within_two_rupees_is_taken_and_withholds_what_it_left_off(self):
        """A cheque is written in whole rupees: ₹29,401 on ₹30,000 at 2% passes, and ₹599 is withheld so
        the payment is exactly the cheque the bank will pay."""
        out = self._request_wo(30000, **self._cheque_fields(29401))
        self._l1_approve(out["name"])
        self.assertEqual(flt(self._payment(out["name"]).amount), 29401.0)
        self.assertEqual(self._tds(out["name"]), [599.0])

    def test_a_born_approved_wo_cheque_within_two_rupees_withholds_exactly_what_it_left_off(self):
        """G8: the Administrator holds L1, so their ₹30,000 request on a ₹29,401 cheque is born Approved. It
        withholds ₹599 Borne By Vendor and the payment is ₹29,401, as when L1 approves it later; never ₹600.02
        grossed up from the net at the rounded 2.0%."""
        out = self._request_wo(30000, raiser=U, **self._cheque_fields(29401))
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount)), (RECON, 29401.0))
        [(tds, _rate, borne_by)] = self._deductions(out["name"])
        self.assertEqual((tds, borne_by), (599.0, payment_tds.BORNE_BY_VENDOR))
        gross = flt(frappe.db.get_value(payment_tds.TDS_DOCTYPE, {"project_payment": out["name"]}, "gross_amount"))
        self.assertEqual(gross, 30000.0)

    def test_a_wo_cheque_keeps_its_request_rate_when_the_vendor_rate_changes(self):
        """Q1 (owner, 2026-11-30): the vendor goes from 2% to 1% before approval; the cheque is printed for
        ₹29,400, so ₹600 is withheld at 2%, not ₹300."""
        out = self._request_wo(30000, **self._cheque_fields(29400))
        frappe.db.set_value("Vendors", self.vendor, "tds_deduction_percentage", 1.0)
        frappe.db.commit()
        self._l1_approve(out["name"])
        self.assertEqual(flt(self._payment(out["name"]).amount), 29400.0)
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_VENDOR)])

    def test_an_online_wo_payment_still_takes_the_rate_of_the_day(self):
        """The cheque rule leaves Online alone: 2% at request, 1% at approval -> ₹300."""
        out = self._request_wo(30000)
        frappe.db.set_value("Vendors", self.vendor, "tds_deduction_percentage", 1.0)
        frappe.db.commit()
        doc = frappe.get_doc(PAYMENT, out["name"])
        doc.update({"status": "Approved", "approval_date": nowdate()})
        doc.save()
        frappe.db.commit()
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount), pay.mode_of_payment), ("Approved", 29700.0, "Online"))
        self.assertEqual(self._deductions(out["name"]), [(300.0, 1.0, payment_tds.BORNE_BY_VENDOR)])

    def test_an_auto_approved_wo_cheque_is_taxed_from_its_cheque_and_moved_on(self):
        """Below ₹15k the payment is born Approved: its TDS is withheld before its Cheque exists (the
        request's flagged amount), then it moves on and the cheque is Issued."""
        out = self._request_wo(10000, **self._cheque_fields(9800))
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount)), (RECON, 9800.0))
        self.assertEqual(self._deductions(out["name"]), [(200.0, 2.0, payment_tds.BORNE_BY_VENDOR)])
        self.assertEqual(self._issued(out["cheque"])[0], "Issued")

    def test_a_company_borne_wo_cheque_is_written_for_the_whole_request(self):
        """A Miscellaneous Services Work Order: the vendor gets ₹30,000, the ₹600 is recorded as the company's."""
        self.sr = self.fx.service_request(self.project, self.vendor, categories=["Miscellaneous Services"])
        frappe.db.commit()
        with self.assertRaisesRegex(frappe.ValidationError, "cheque for ₹30,000"):
            self._request_wo(30000, **self._cheque_fields(29400))
        frappe.db.rollback()

        out = self._request_wo(30000, **self._cheque_fields(30000))
        self._l1_approve(out["name"])
        self.assertEqual(flt(self._payment(out["name"]).amount), 30000.0)
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_COMPANY)])

    def test_a_vendor_given_a_rate_after_the_request_has_it_recorded_as_company_tds(self):
        """Q2 (owner, 2026-11-30): no rate at request, so the cheque is the whole ₹30,000; 2% by approval.
        The cheque can't change, so the payment stays whole and the ₹600 is the company's."""
        frappe.db.set_value("Vendors", self.vendor, "tds_deduction_percentage", 0)
        frappe.db.commit()
        out = self._request_wo(30000, **self._cheque_fields(30000))
        frappe.db.set_value("Vendors", self.vendor, "tds_deduction_percentage", 2.0)
        frappe.db.commit()
        self._l1_approve(out["name"])
        self.assertEqual(flt(self._payment(out["name"]).amount), 30000.0)
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_COMPANY)])

    def test_a_wo_cheque_the_requester_says_the_company_bears_is_whole_and_company_tds(self):
        """The Vendor / Company choice: an ordinary Work Order at 2%, Company chosen. The cheque is the whole
        ₹30,000, the approve dialog and the Work Order page say the company pays ₹600 on top, the timeline
        says who chose it, and approval records ₹600 Borne By Company with the payment whole."""
        out = self._request_wo(30000, tds_by_company=1, **self._cheque_fields(30000))
        self.assertTrue(frappe.get_all("Comment", filters={
            "reference_doctype": PAYMENT, "reference_name": out["name"],
            "content": ["like", "%TDS borne by the company%"]}))
        [line] = get_cheque_approval(out["name"])["lines"]
        self.assertEqual(line["tds_from_cheque"]["borne_by"], payment_tds.BORNE_BY_COMPANY)
        self.assertEqual(waiting_payment_forecasts(self.sr)[out["name"]]["borne_by"], payment_tds.BORNE_BY_COMPANY)

        self._l1_approve(out["name"])
        self.assertEqual(flt(self._payment(out["name"]).amount), 30000.0)
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_COMPANY)])

    def test_choosing_company_still_refuses_a_cheque_not_written_for_the_whole_amount(self):
        """Company chosen means the cheque is the whole ₹30,000: a ₹29,400 cheque is refused, nothing made."""
        with self.assertRaisesRegex(frappe.ValidationError, "cheque for ₹30,000"):
            self._request_wo(30000, tds_by_company=1, **self._cheque_fields(29400))
        frappe.db.rollback()
        self.assertEqual(self._payments_of(SR, self.sr), [])

    def test_a_whole_amount_cheque_one_rupee_short_is_refused_and_nothing_is_created(self):
        """G9 (replaces review #4's "₹29,999 is Company TDS"; owner, 2026-11-30): a whole-amount cheque is the
        request to the rupee, so the books and the bank agree. Company chosen, and a Misc Work Order: ₹29,999
        on ₹30,000 is refused and nothing is made."""
        for fields in ({"tds_by_company": 1}, {}):
            if not fields:
                self.sr = self.fx.service_request(self.project, self.vendor, categories=["Miscellaneous Services"])
                frappe.db.commit()
            cheque = self._cheque_fields(29999)
            with self.assertRaisesRegex(
                frappe.ValidationError, "cheque for ₹30,000, the whole amount requested. The cheque says ₹29,999."
            ):
                self._request_wo(30000, **fields, **cheque)
            frappe.db.rollback()
            self.assertEqual(self._payments_of(SR, self.sr), [])
            self.assertEqual(frappe.get_all("Cheques", filters={"cheque_no": cheque["cheque_no"]}, pluck="name"), [])

    def test_a_waiting_vendor_cheque_previews_the_tds_its_cheque_left_off_not_todays_rate(self):
        """Review #3: 2% at request (₹29,400 cheque), 1% by approval day. The Work Order page and the approve
        dialogs preview ₹600 Vendor, what approval will record, not ₹300 at today's rate."""
        out = self._request_wo(30000, **self._cheque_fields(29400))
        frappe.db.set_value("Vendors", self.vendor, "tds_deduction_percentage", 1.0)
        frappe.db.commit()
        expected = {"rate": 2.0, "tds": 600.0, "vendor_gets": 29400.0, "borne_by": payment_tds.BORNE_BY_VENDOR}
        self.assertEqual(waiting_payment_forecasts(self.sr)[out["name"]], expected)
        rows = frappe.get_all(PAYMENT, filters={"name": out["name"]}, fields=[
            "name", "document_type", "document_name", "vendor", "amount", "is_gst_payment"])
        self.assertEqual(payment_forecasts(rows)[out["name"]], expected)

    def test_a_wo_gst_payment_cheque_is_written_for_the_whole_amount_untaxed(self):
        """A GST payment is never taxed (ADR-0030): its cheque is the whole amount, nothing is withheld.
        Raised by the Administrator system account, the one raiser with no GST request (`raises_gst_directly`)."""
        self.sr = self.fx.service_request(self.project, self.vendor, gst=True, gst_invoiced=10000000)
        frappe.db.commit()
        out = self._request_wo(20000, raiser=U, is_gst_payment=1, **self._cheque_fields(20000))
        self._l1_approve(out["name"])
        self.assertEqual(flt(self._payment(out["name"]).amount), 20000.0)
        self.assertEqual(self._deductions(out["name"]), [])

    def test_bulk_approve_takes_a_wo_cheques_tds_then_moves_it_on(self):
        out = self._request_wo(20000, **self._cheque_fields(19600))
        with patch.object(bulk_actions, "_emit_approve_summary"):
            res = bulk_actions.bulk_lead_approve_payments([out["name"]], "approve")["data"]
        self.assertEqual(res["succeeded"], [out["name"]])
        self.assertEqual(res["tds_failed"], [])
        self.assertEqual((self._payment(out["name"]).status, flt(self._payment(out["name"]).amount)), (RECON, 19600.0))
        self.assertEqual(self._tds(out["name"]), [400.0])
        self.assertEqual(self._issued(out["cheque"])[0], "Issued")

    def test_bulk_approve_keeps_a_company_wo_cheque_whole_with_company_tds(self):
        """Company chosen, ₹30,000 at 2%, a ₹30,000 cheque. L1's bulk approve finishes it (₹15k-50k): the
        payment stays ₹30,000, the ₹600 is recorded as the company's, and it moves on with its cheque Issued."""
        out = self._request_wo(30000, tds_by_company=1, **self._cheque_fields(30000))
        with patch.object(bulk_actions, "_emit_approve_summary"):
            res = bulk_actions.bulk_lead_approve_payments([out["name"]], "approve")["data"]
        self.assertEqual((res["succeeded"], res["failed"], res["tds_failed"]), ([out["name"]], [], []))
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount)), (RECON, 30000.0))
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_COMPANY)])
        self.assertEqual(self._issued(out["cheque"])[0], "Issued")

    def test_bulk_l1_forwards_wo_cheques_above_50k_untaxed_and_bulk_ceo_takes_tds_from_each_cheque(self):
        """Two ₹60,000 requests at 2% on one Work Order: Vendor (a ₹58,800 cheque) and Company (₹60,000).
        Both cheques are above ₹50,000, so L1's bulk approve forwards them to the CEO with nothing withheld
        and the cheques still Approval Pending. The CEO's bulk approve then takes each one's TDS from its
        cheque in the same run: ₹1,200 Vendor (payment ₹58,800), ₹1,200 Company (payment ₹60,000), both
        moved on with their cheques Issued."""
        vendor = self._request_wo(60000, **self._cheque_fields(58800))
        company = self._request_wo(60000, tds_by_company=1, **self._cheque_fields(60000))
        both = [vendor["name"], company["name"]]

        with patch.object(bulk_actions, "_emit_approve_summary"):
            res = bulk_actions.bulk_lead_approve_payments(both, "approve")["data"]
        self.assertEqual((sorted(res["succeeded"]), res["failed"]), (sorted(both), []))
        for out, gross in ((vendor, 60000.0), (company, 60000.0)):
            pay = self._payment(out["name"])
            self.assertEqual((pay.status, flt(pay.amount)), ("CEO Pending", gross))
            self.assertEqual(self._deductions(out["name"]), [])
            self.assertEqual(self._issued(out["cheque"])[0], "Approval Pending")

        frappe.set_user(CEO_AUTHORIZED_USER)
        try:
            with patch.object(bulk_actions, "_emit_approve_summary"):
                res = bulk_actions.bulk_ceo_approve_payments(both, "approve")["data"]
        finally:
            frappe.set_user(U)
        self.assertEqual((sorted(res["succeeded"]), res["failed"], res["tds_failed"]), (sorted(both), [], []))
        for out, net, borne_by in ((vendor, 58800.0, payment_tds.BORNE_BY_VENDOR),
                                   (company, 60000.0, payment_tds.BORNE_BY_COMPANY)):
            pay = self._payment(out["name"])
            self.assertEqual((pay.status, flt(pay.amount)), (RECON, net))
            self.assertEqual(flt(pay.amount), self._line_amount(out["cheque"]))
            self.assertEqual(self._deductions(out["name"]), [(1200.0, 2.0, borne_by)])
            self.assertEqual(self._issued(out["cheque"])[0], "Issued")

    def test_a_wo_cheque_payment_already_in_flight_finishes_as_it_is(self):
        """One requested before the rule keeps saving and moving: CEO approval takes it on."""
        name = self.cheques.plant_payment(
            self.fx, "CEO Pending", project=self.project, vendor=self.vendor, document=(SR, self.sr),
            amount=60000, cheque_no=self.cheques.number(),
        )
        self.cheques.put_on_old_type_cheque(name)  # in flight on a cheque from before the rule
        frappe.set_user(CEO_AUTHORIZED_USER)
        try:
            ceo_approve_payment(name)
            frappe.db.commit()
        finally:
            frappe.set_user(U)
        pay = self._payment(name)
        self.assertEqual((pay.status, pay.mode_of_payment, flt(pay.amount)), (RECON, "Cheque", 58800.0))
        self.assertEqual(self._tds(name), [1200.0])

    # -- the bank pays a Work Order cheque (Bulk Import Transactions, ADR-0035 Amendment D) -------------
    @staticmethod
    def _digits():
        """A cheque number the ICICI statement's cheque column can carry: digits only, nothing else has it."""
        return "00" + str(int(frappe.generate_hash(length=10), 16))[-7:].rjust(7, "1")

    def _bank_pays(self, cheque_no, amount):
        """The Accountant imports an ICICI statement with one debit paying cheque `cheque_no`, and the match
        runs (`review.match_batch`, what the Import statement dialog runs). Returns the line."""
        tid = f"TWOCHQ{frappe.generate_hash(length=6).upper()}"
        filename = f"test-wo-cheque-{tid}.csv"
        batch = _stage_icici_statement([{
            "tid": tid, "day": datetime.strptime(nowdate(), "%Y-%m-%d"), "cheque": cheque_no.lstrip("0"),
            "narration": "CLG/TEST CHEQUE VENDOR/HSB", "amount": flt(amount), "credit": False,
        }], filename).name
        frappe.db.commit()
        self.addCleanup(ChequeFixture.purge_rows, [
            ("Outflow Row Match", {"import_batch": batch}),
            ("File", {"file_url": f"/private/files/{filename}"}),
            ("Outflow Import Row", {"import_batch": batch}),
            ("Outflow Import Batch", {"name": batch}),
        ])
        match_batch(batch)
        return frappe.db.get_value("Outflow Import Row", {"import_batch": batch},
                                   ["name", "row_status", "outcome_note"], as_dict=True)

    def _cleared(self, cheque):
        return frappe.db.get_value("Cheques", cheque, ["status", "cleared_by"], as_dict=True)

    def test_a_wo_cheque_the_bank_pays_before_approval_is_approved_taxed_from_its_cheque_and_paid(self):
        """G1: ₹30,000 requested at 2%, a ₹29,400 cheque, still Requested when the bank pays ₹29,400. The import
        approves it as for a PO cheque: ₹600 Borne By Vendor, payment ₹29,400 Paid, cheque Cleared."""
        out = self._request_wo(30000, **self._cheque_fields(29400, cheque_no=self._digits()))
        self.assertEqual(self._payment(out["name"]).status, "Requested")

        line = self._bank_pays(self._payment(out["name"]).cheque_no, 29400)

        self.assertEqual(line.row_status, "Settled", line.outcome_note)
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount)), ("Paid", 29400.0))
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_VENDOR)])
        self.assertEqual(tuple(self._cleared(out["cheque"]).values()), ("Cleared", "Bank import"))

    def test_a_ceo_pending_wo_cheque_the_bank_pays_is_approved_taxed_from_its_cheque_and_paid(self):
        """G1 at CEO Pending: ₹60,000 at 2% on a ₹58,800 cheque waits for the CEO when the bank pays ₹58,800. The
        import approves it: ₹1,200 Borne By Vendor, payment ₹58,800 Paid."""
        out = self._request_wo(60000, **self._cheque_fields(58800, cheque_no=self._digits()))
        # L1 approves above ₹50k as the browser does: on to the CEO, no tax yet.
        doc = frappe.get_doc(PAYMENT, out["name"])
        doc.update({"status": "CEO Pending", "approval_date": nowdate()})
        doc.save()
        frappe.db.commit()
        self.assertEqual((self._payment(out["name"]).status, self._tds(out["name"])), ("CEO Pending", []))

        line = self._bank_pays(self._payment(out["name"]).cheque_no, 58800)

        self.assertEqual(line.row_status, "Settled", line.outcome_note)
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount)), ("Paid", 58800.0))
        self.assertEqual(self._deductions(out["name"]), [(1200.0, 2.0, payment_tds.BORNE_BY_VENDOR)])

    def test_a_company_wo_cheque_the_bank_pays_before_approval_is_paid_whole(self):
        """G1, Company chosen: the ₹30,000 cheque is paid before approval; the payment stays ₹30,000 and
        Paid, ₹600 Borne By Company."""
        out = self._request_wo(30000, tds_by_company=1, **self._cheque_fields(30000, cheque_no=self._digits()))

        line = self._bank_pays(self._payment(out["name"]).cheque_no, 30000)

        self.assertEqual(line.row_status, "Settled", line.outcome_note)
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount)), ("Paid", 30000.0))
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_COMPANY)])
        self.assertEqual(self._cleared(out["cheque"]).status, "Cleared")

    def test_a_cancelled_wo_cheque_the_bank_pays_anyway_names_the_work_orders_later_payment(self):
        """G3: the ₹29,400 cheque is cancelled, the Work Order is then paid ₹10,000 online (born Approved,
        ₹9,800 after its ₹200 TDS), and the bank pays the cheque after all. The review warns of a possible double payment and names the online payment,
        as it does for a PO cheque."""
        out = self._request_wo(30000, **self._cheque_fields(29400, cheque_no=self._digits()))
        cancel(out["cheque"], note="Vendor lost the cheque", user=U)
        frappe.db.commit()
        # The cancel happened an hour ago; the Work Order was then paid online. Raw on purpose (test setup):
        # a history row's time only, which no hook reads.
        frappe.db.sql(
            """UPDATE "tabCheque Status History" SET changed_at = NOW() - INTERVAL '1 hour'
               WHERE parent = %s AND to_status = 'Cancelled'""", (out["cheque"],),
        )
        frappe.db.commit()
        online = self._request_wo(10000)["name"]

        line = self._bank_pays(self._payment(out["name"]).cheque_no, 29400)

        self.assertEqual(line.row_status, "Settled", line.outcome_note)
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, flt(pay.amount)), ("Paid", 29400.0))  # revived, taxed from its cheque (G1)
        self.assertEqual(self._deductions(out["name"]), [(600.0, 2.0, payment_tds.BORNE_BY_VENDOR)])
        self.assertIn(f"Check for double payment: {self.sr} has {online} (₹9,800, Approved)", line.outcome_note)
        shown = bank_import.cheque_outcomes([line.name])[line.name]
        self.assertEqual([d["payment"] for d in shown["double_payments"]], [online])

    # -- the Cheque starts Pending and is Issued on approval (#1479, spec #1477) ----------------
    def test_a_cheque_waiting_for_approval_is_pending_with_no_issue_date(self):
        term = self._term(60000)
        out = self._request_po(term, 60000, **self._cheque_fields(60000))
        [payment] = self._payments_of(PO, self.po)
        self.assertEqual(frappe.db.get_value(PAYMENT, payment, "status"), "CEO Pending")
        self.assertEqual(self._issued(out["cheque"]), ("Approval Pending", None, [(None, "Approval Pending")]))

    def test_a_payment_born_approved_makes_an_issued_cheque_dated_its_approval(self):
        term = self._term(20000)
        out = self._request_po(term, 20000, **self._cheque_fields(20000))
        [payment] = self._payments_of(PO, self.po)
        approved_on = str(frappe.db.get_value(PAYMENT, payment, "approval_date"))
        self.assertEqual(approved_on, nowdate())
        self.assertEqual(self._issued(out["cheque"]), ("Issued", approved_on, [(None, "Approval Pending"), ("Approval Pending", "Issued")]))

    def test_a_born_approved_payment_whose_move_fails_leaves_its_cheque_pending(self):
        term = self._term(20000)
        with patch(
            "nirmaan_stack.services.cheque_payments.move_to_reconciliation", side_effect=RuntimeError("boom")
        ):
            out = self._request_po(term, 20000, **self._cheque_fields(20000))
        [payment] = self._payments_of(PO, self.po)
        self.assertEqual(frappe.db.get_value(PAYMENT, payment, "status"), "Approved")
        self.assertEqual(self._issued(out["cheque"]), ("Approval Pending", None, [(None, "Approval Pending")]))

    def test_an_online_wo_request_makes_no_cheque(self):
        out = self._request_wo(10000)
        self.assertIsNone(out["cheque"])
        pay = self._payment(out["name"])
        self.assertEqual((pay.status, pay.mode_of_payment, pay.cheque), ("Approved", "Online", None))

    # -- the PO page (a payment term) -----------------------------------------------------------
    def test_a_po_cheque_request_makes_the_payment_and_a_one_line_cheque(self):
        term = self._term(20000)
        out = self._request_po(term, 20000, **self._cheque_fields(20000))
        [payment] = self._payments_of(PO, self.po)
        # A PO withholds no tax: raised by an L1 holder, born Approved, then straight on.
        pay = self._payment(payment)
        self.assertEqual((pay.status, flt(pay.amount)), (RECON, 20000.0))
        self.assertEqual(
            tuple(frappe.db.get_value(TERMS, term, ["term_status", "project_payment"])), (RECON, payment)
        )
        self._assert_one_line_cheque(out["cheque"], payment, record=(PO, self.po), amount=20000.0, status="Issued")
        self.assertEqual(self._cheque(out["cheque"]).bank, "ICICI Bank")

    def test_the_cheque_amount_picks_the_approval_a_request_starts_at(self):
        """C3 (#1480): a Rs 20,000 payment on a cheque written for Rs 60,000 is tiered on the cheque. Raised
        by an L1 holder it would be born Approved on its own amount; on the cheque's it waits for the CEO."""
        term = self._term(20000)
        out = self._request_po(term, 20000, **self._cheque_fields(60000))
        [payment] = self._payments_of(PO, self.po)
        self.assertEqual(self._payment(payment).status, "CEO Pending")
        self.assertEqual(self._issued(out["cheque"])[0], "Approval Pending")

    # -- refusals: nothing is created -----------------------------------------------------------
    def test_cheque_mode_without_a_photo_is_refused(self):
        with self.assertRaisesRegex(frappe.ValidationError, "Upload the photo of the cheque"):
            self._request_wo(10000, **self._cheque_fields(9800, cheque_attachment=None))
        frappe.db.rollback()
        self.assertEqual(self._payments_of(SR, self.sr), [])

        term = self._term(20000)
        with self.assertRaisesRegex(frappe.ValidationError, "Upload the photo of the cheque"):
            self._request_po(term, 20000, **self._cheque_fields(20000, cheque_attachment=""))
        frappe.db.rollback()
        self.assertEqual(self._payments_of(PO, self.po), [])
        self.assertEqual(frappe.db.get_value(TERMS, term, "term_status"), "Created")

    def test_a_wo_cheque_through_the_po_term_request_is_refused_and_nothing_is_made(self):
        """The PO page's term endpoint takes no Work Order cheque (owner, 2026-11-30): a Work Order cheque is
        requested from the Work Order page, where its cheque is checked against the TDS (Rule 1). Nothing is
        written: no payment, no Cheque, and the term stays unlinked."""
        term = self._term(30000)
        fields = self._cheque_fields(25000)
        with self.assertRaisesRegex(frappe.ValidationError, "requested from the Work Order page"):
            create_project_payment(
                doctype=SR, docname=self.sr, vendor=self.vendor, amount=30000, project=self.project,
                ptname=term, **fields,
            )
        frappe.db.rollback()
        self.assertEqual(self._payments_of(SR, self.sr), [])
        self.assertEqual(frappe.get_all("Cheques", filters={"cheque_no": fields["cheque_no"]}, pluck="name"), [])
        self.assertEqual(
            tuple(frappe.db.get_value(TERMS, term, ["term_status", "project_payment"])), ("Created", None)
        )

    def _record_cheque(self, number, *, bank="ICICI Bank", bank_name=None):
        """An Ad-hoc cheque already recorded (before #1482, the report took one)."""
        return self.cheques.plant_cheque(
            bank=bank, bank_name=bank_name, cheque_no=number, cheque_date=nowdate(), amount=5000,
            vendor=self.vendor, description="Advance", attachment=PHOTO,
        )

    def test_a_recorded_bank_and_number_refuses_the_wo_request(self):
        number = self.cheques.number()
        recorded = self._record_cheque(number)
        with self.assertRaises(DuplicateChequeError) as refused:
            self._request_wo(10000, **self._cheque_fields(9800, cheque_no=number))
        frappe.db.rollback()
        self.assertIn(
            f"Cheque {number} (ICICI Bank) already exists. A payment made here gets its own new cheque. "
            f"To put this payment on {number}, request it as Online, then add it to the cheque in "
            "the Cheque Tracker.",
            str(refused.exception),
        )
        self.assertEqual(self._payments_of(SR, self.sr), [])
        self.assertEqual(frappe.get_all("Cheques", filters={"cheque_no": number}, pluck="name"), [recorded])

    def test_a_po_cheque_request_on_another_bank_is_refused_and_nothing_is_made(self):
        """A Payment cheque is drawn on ICICI Bank, the only bank whose statement clears it (#1516)."""
        term = self._term(20000)
        number = self.cheques.number()
        with self.assertRaisesRegex(frappe.ValidationError, "A Payment cheque is drawn on ICICI Bank"):
            self._request_po(
                term, 20000, **self._cheque_fields(20000, cheque_no=number, bank="Others", bank_name="HDFC Bank")
            )
        frappe.db.rollback()
        self.assertEqual(self._payments_of(PO, self.po), [])
        self.assertEqual(
            tuple(frappe.db.get_value(TERMS, term, ["term_status", "project_payment"])), ("Created", None)
        )
        self.assertEqual(frappe.get_all("Cheques", filters={"cheque_no": number}, pluck="name"), [])

    def test_the_same_number_on_another_bank_is_not_a_duplicate(self):
        number = self.cheques.number()
        ChequeFixture.move_to_other_bank(self._record_cheque(self.cheques.number()), "HDFC Bank", cheque_no=number)
        out = self._request_po(self._term(20000), 20000, **self._cheque_fields(20000, cheque_no=number))
        self.assertTrue(out["cheque"])

    def test_a_cheque_recorded_in_between_takes_the_payment_back(self):
        # Another user records the number after the pre-check passed: the Cheque's own validate
        # refuses it, and the payment -- already committed by its after_insert (the CEO's
        # notification) -- is withdrawn.
        number = self.cheques.number()
        self._record_cheque(number)
        # Only the pre-check's lookup is blinded; the Cheques `validate` controller still sees it.
        term = self._term(60000)
        # Deleting a PO payment recounts the Vendor's credit and saves the Vendor, whose hook needs the
        # category JSON every real Vendor carries; the fixture's bare Vendor has none.
        frappe.db.set_value("Vendors", self.vendor, "vendor_category", '{"categories": []}', update_modified=False)
        frappe.db.commit()
        with patch("nirmaan_stack.services.cheques.writer.existing_cheque", return_value=None):
            with self.assertRaises(frappe.ValidationError):
                self._request_po(term, 60000, **self._cheque_fields(60000, cheque_no=number))
        frappe.db.rollback()
        self.assertEqual(self._payments_of(PO, self.po), [])

    # -- the dialog's lookup --------------------------------------------------------------------
    def test_the_dialog_finds_a_recorded_cheque_with_the_submit_refusal(self):
        number = self.cheques.number()
        cheque = self._record_cheque(number)
        found = find_cheque(bank="ICICI Bank", cheque_no=f" {number} ")
        self.assertEqual(
            {k: found[k] for k in ("cheque", "cheque_no", "bank_label", "status")},
            {"cheque": cheque, "cheque_no": number, "bank_label": "ICICI Bank", "status": "Issued"},
        )
        self.assertTrue(found["message"].startswith(f"Cheque {number} (ICICI Bank) already exists."))
        self.assertIsNone(find_cheque(bank="ICICI Bank", cheque_no=self.cheques.number()))
