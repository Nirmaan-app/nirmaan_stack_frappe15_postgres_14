# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# See license.txt

"""Generated invoices on a GST-off Work Order: generate, print and void, as the roles that use them
(#1546, spec #1528; GLOSSARY *Generated invoice*, *RA number*).

Run:  DEVENV test --module nirmaan_stack.api.service_requests.test_generated_invoices

⚠️ RUNS AGAINST THE SITE DATABASE. Rows are planted with the GST Hold fixture (`TEST-GSTH-*`) and
purged after each test; generate and void commit, so a rollback alone would not clean up.
"""

import threading
import time
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, getdate, set_request, today

from nirmaan_stack.api.delivery_notes.update_invoice_data import delete_invoice_entry
from nirmaan_stack.api.invoices.approve_vendor_invoice import approve_vendor_invoice
from nirmaan_stack.api.service_requests import generated_invoices as api
from nirmaan_stack.api.service_requests.generated_invoices import (
    delete_generated_invoice,
    generate_invoice,
    get_generated_invoices,
    upload_signed_copy,
    void_invoice,
)
from nirmaan_stack.api.vendor.test_gst_hold import U, _Fixture

SR = "Service Requests"
GI = "WO Generated Invoice"
NIRMAAN_GST = "29ABFCS9095N1Z9"
PROCUREMENT = "Nirmaan Procurement Executive Profile"
ACCOUNTANT = "Nirmaan Accountant Profile"
#: The doctypes a test's deletes leave Deleted Document copies of.
DELETED_COPIES = (GI, "Vendor Invoices", "Nirmaan Attachments")


class GeneratedInvoiceTestCase(FrappeTestCase):
    def setUp(self):
        super().setUp()
        frappe.set_user(U)
        self.addCleanup(frappe.set_user, U)
        self.fx = _Fixture()
        self.addCleanup(self.fx.purge)
        # Cleanups run LIFO: these run before the purge, so its commit keeps none of them.
        self.addCleanup(self._purge_invoices)
        self.project = self.fx.project()
        self.vendor = self.fx.vendor()

    def _purge_invoices(self):
        frappe.db.rollback()  # a failed test may leave a poisoned transaction
        # Never pad an empty list with "": `("in", [""])` matches the site's real rows with a blank link
        # (`frappe.get_all` reads it as ifnull(col, '') in ('')), and deletes them.
        srs = self.fx.srs
        if not srs:
            return
        names = frappe.get_all(GI, filters={"work_order": ("in", srs)}, pluck="name")
        if names:
            frappe.db.delete("Version", {"ref_doctype": GI, "docname": ("in", names)})
            frappe.db.delete(GI, {"name": ("in", names)})
        invoices = frappe.get_all("Vendor Invoices", filters={"document_name": ("in", srs)}, pluck="name")
        frappe.db.delete("Nirmaan Attachments", {"associated_docname": ("in", srs + invoices)})
        # A Vendor Invoice a test deleted in Desk leaves its scan, filed under the fixture project.
        frappe.db.delete("Nirmaan Attachments", {"project": ("in", self.fx.projects)})
        if invoices:
            frappe.db.delete("Version", {"ref_doctype": "Vendor Invoices", "docname": ("in", invoices)})
            frappe.db.delete("Vendor Invoices", {"name": ("in", invoices)})
        frappe.db.delete("Nirmaan Notifications", {"docname": ("in", srs)})
        # What a test deleted left a Deleted Document copy (and its Version rows): found by the fixtures'
        # own hashed names inside the copy, never by an empty filter.
        copies = []
        for key in srs + self.fx.projects:
            copies += frappe.get_all("Deleted Document", fields=["name", "deleted_doctype", "deleted_name"],
                                     filters={"deleted_doctype": ("in", DELETED_COPIES), "data": ("like", f"%{key}%")})
        for copy in copies:
            frappe.db.delete("Version", {"ref_doctype": copy.deleted_doctype, "docname": copy.deleted_name})
        if copies:
            frappe.db.delete("Deleted Document", {"name": ("in", [c.name for c in copies])})

    def _wo(self, *, amount=100_000, paid=0, gst="false", **fields):
        """An Approved WO of `amount` with `paid` of Amount Paid (incl. TDS) and a Nirmaan GST."""
        wo = self.fx.work_order(self.project, self.vendor, amount, gst=gst)
        total = flt(frappe.db.get_value(SR, wo, "total_amount"))
        frappe.db.set_value(SR, wo, {"amount_paid": paid, "amount_due": total - paid,
                                     "project_gst": NIRMAAN_GST, **fields})
        return wo

    def _pay(self, wo, paid):
        """Set the WO's Amount Paid (incl. TDS), as its Paid payments would."""
        total = flt(frappe.db.get_value(SR, wo, "total_amount"))
        frappe.db.set_value(SR, wo, {"amount_paid": paid, "amount_due": total - paid})

    def _vendor_invoice(self, wo, amount, status, invoice_no=""):
        doc = frappe.new_doc("Vendor Invoices")
        doc.update({"document_type": SR, "document_name": wo, "project": self.project, "vendor": self.vendor,
                    "invoice_no": invoice_no or frappe.generate_hash(length=6), "invoice_date": today(),
                    "invoice_amount": amount, "invoice_base_amount": amount, "status": status})
        doc.name = f"TEST-GSTH-VI-{frappe.generate_hash(length=8)}"
        doc.db_insert()  # no invoice hooks: only the row matters here
        return doc.name

    def _user(self, profile):
        user = frappe.db.get_value("Nirmaan Users", {"role_profile": profile, "name": ("!=", U)}, "name")
        if not user:
            self.skipTest(f"no {profile} user on this site")
        return user

    def _on_project(self, user, project=None):
        """A real user only sees projects they are on: put them on the fixture's (or `project`) for this test."""
        perm = frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Projects",
                               "for_value": project or self.project}).insert(ignore_permissions=True)
        frappe.db.commit()
        self.addCleanup(self._remove_permission, perm.name)
        return user

    @staticmethod
    def _remove_permission(name):
        """Must survive a poisoned transaction: it would otherwise leave a real user on a test project.
        delete_doc, not frappe.db.delete: only on_trash drops the user's cached permissions."""
        frappe.db.rollback()
        frappe.delete_doc("User Permission", name, force=True, ignore_permissions=True, ignore_missing=True)
        frappe.db.commit()

    def _as(self, user, fn, *args, **kwargs):
        frappe.set_user(user)
        try:
            return fn(*args, **kwargs)
        finally:
            frappe.set_user(U)

    def _generate(self, wo, amount, **kw):
        """An RA of `amount`, or the FINAL when it brings what is billed to the WO amount."""
        return generate_invoice(wo, amount=amount, **kw)

    def _stored(self, name):
        return frappe.db.get_value(GI, name, ["ra_number", "invoice_type", "amount", "invoice_no", "status",
                                              "void_reason", "invoice_date"], as_dict=True)


class TestRaNumbers(GeneratedInvoiceTestCase):
    def test_two_generates_get_ra_1_and_ra_2_with_the_amount_and_number_saved(self):
        wo = self._wo()
        first = self._generate(wo, 10_000, invoice_date="2026-10-21")
        second = self._generate(wo, 5_000.5, invoice_date="2026-10-21")

        stored = self._stored(first["name"])
        self.assertEqual((stored.ra_number, stored.invoice_type, flt(stored.amount), stored.status),
                         (1, "RA", 10_000, "Generated"))
        self.assertEqual(stored.invoice_no, f"INV-26-27-{self.project[-5:]}-{wo[-5:]}-RA-1")
        self.assertEqual(getdate(stored.invoice_date), getdate("2026-10-21"))
        self.assertEqual((self._stored(second["name"]).ra_number, flt(self._stored(second["name"]).amount)),
                         (2, 5_000.5))

    def test_a_void_burns_its_number(self):
        wo = self._wo()
        void_invoice(self._generate(wo, 10_000)["name"], "Wrong amount")
        self.assertEqual(self._stored(self._generate(wo, 9_000)["name"]).ra_number, 2)

    def test_an_older_work_order_starts_after_the_highest_ra_already_used(self):
        wo = self._wo(legacy_print_invoice_no=f"INV-25-26-{self.project[-5:]}-RA-3")
        self._vendor_invoice(wo, 1_000, "Approved", invoice_no="RA-5")
        self.assertEqual(self._stored(self._generate(wo, 1_000)["name"]).ra_number, 6)

    def test_a_rejected_vendor_invoice_holds_no_number(self):
        """A Rejected invoice bills nothing, so its "RA-n" is not counted (ADR-0040 Amdt B)."""
        wo = self._wo(legacy_print_invoice_no=f"INV-25-26-{self.project[-5:]}-RA-3")
        self._vendor_invoice(wo, 1_000, "Rejected", invoice_no="RA-5")
        self.assertEqual(self._stored(self._generate(wo, 1_000)["name"]).ra_number, 4)

    def test_the_number_is_never_typed(self):
        wo = self._wo()
        with self.assertRaises(TypeError):
            generate_invoice(wo, amount=1_000, ra_number=7)

    def test_a_concurrent_pair_never_shares_a_number(self):
        """Two generates at once on one WO: the second waits for the first, then takes the next
        number. Each runs on its own connection and commits, as two web requests would."""
        wo = self._wo()
        frappe.db.commit()  # the other connections see committed rows only

        first_inside, release_first = threading.Event(), threading.Event()
        first_out, second_out = {}, {}
        real_new_record = api._new_record

        def paused_new_record(fields):
            if threading.current_thread() is first:
                first_inside.set()
                release_first.wait(30)
            return real_new_record(fields)

        site = (frappe.local.site, frappe.local.sites_path, wo)
        first = threading.Thread(target=_generate_on_own_connection, args=(*site, 10_000, first_out))
        second = threading.Thread(target=_generate_on_own_connection, args=(*site, 5_000, second_out))
        with patch.object(api, "_new_record", paused_new_record):
            first.start()
            try:
                self.assertTrue(first_inside.wait(30), first_out.get("error"))
                second.start()
                time.sleep(1.5)
                self.assertTrue(second.is_alive(), "the second generate did not wait for the first")
            finally:
                release_first.set()
                first.join(30)
                if second.ident:
                    second.join(30)

        self.assertNotIn("error", first_out, first_out.get("error"))
        self.assertNotIn("error", second_out, second_out.get("error"))
        self.assertEqual((first_out["ra_number"], second_out["ra_number"]), (1, 2))

    def test_the_database_refuses_a_second_record_with_the_same_number(self):
        wo = self._wo()
        first = frappe.get_doc(GI, self._generate(wo, 1_000)["name"])
        copy = frappe.copy_doc(first)
        copy.flags.made_by_generate = True
        frappe.db.savepoint("duplicate")
        with self.assertRaises(frappe.DuplicateEntryError):
            copy.insert(ignore_permissions=True)
        frappe.db.rollback(save_point="duplicate")


def _generate_on_own_connection(site, sites_path, wo, amount, out):
    frappe.init(site=site, sites_path=sites_path)
    try:
        frappe.connect()
        frappe.set_user("Administrator")
        result = generate_invoice(wo, amount=amount)
        frappe.db.commit()
        out["ra_number"] = result["ra_number"]
    except Exception as e:
        frappe.db.rollback()
        out["error"] = e
    finally:
        frappe.destroy()


class TestAmountLimit(GeneratedInvoiceTestCase):
    """At least the paid amount not yet billed, at most what is left of the WO (owner, 2026-11-06, ADR-0040 Amdt C)."""

    def _wo_with_bills(self):
        """1,00,000 WO, 60,000 paid; billed 30,000: a Pending and an Approved invoice and a generated
        one not yet uploaded. A Rejected invoice and a Voided generated one count for nothing. So an
        invoice now bills 30,000 to 70,000."""
        wo = self._wo()
        self._vendor_invoice(wo, 10_000, "Pending")
        self._vendor_invoice(wo, 5_000, "Approved")
        self._vendor_invoice(wo, 20_000, "Rejected")
        self._generate(wo, 15_000)
        void_invoice(self._generate(wo, 7_000)["name"], "Duplicate")
        self._pay(wo, 60_000)
        return wo

    def test_an_amount_below_the_paid_not_yet_billed_is_refused_with_it_in_the_message(self):
        wo = self._wo_with_bills()
        with self.assertRaisesRegex(frappe.ValidationError, "at least ₹30,000"):
            self._generate(wo, 29_999.99)
        self.assertEqual(flt(self._stored(self._generate(wo, 30_000)["name"]).amount), 30_000)

    def test_an_amount_above_what_is_left_of_the_work_order_is_refused_with_it_in_the_message(self):
        wo = self._wo_with_bills()
        with self.assertRaisesRegex(frappe.ValidationError, "at most ₹70,000"):
            self._generate(wo, 70_000.01)
        self.assertEqual(self._stored(self._generate(wo, 70_000)["name"]).invoice_type, "FINAL")

    def test_an_invoice_may_run_ahead_of_payment_and_the_next_covers_what_is_paid_beyond_it(self):
        """WO 10,000 (the owner's example): 3,000 paid, RA-1 bills 7,000. At 7,000 paid nothing is owed;
        at 9,000 the next must bill 2,000 to 3,000; at 10,000 the last 1,000 is the FINAL."""
        wo = self._wo(amount=10_000, paid=3_000)
        with self.assertRaisesRegex(frappe.ValidationError, "at least ₹3,000"):
            self._generate(wo, 2_999)
        self.assertEqual(self._generate(wo, 7_000)["ra_number"], 1)

        self._pay(wo, 7_000)
        state = get_generated_invoices(wo)
        self.assertEqual((state["min_amount"], state["max_amount"]), (0, 3_000))

        self._pay(wo, 9_000)
        with self.assertRaisesRegex(frappe.ValidationError, "at least ₹2,000"):
            self._generate(wo, 1_999)
        self.assertEqual(self._generate(wo, 2_000)["ra_number"], 2)

        self._pay(wo, 10_000)
        with self.assertRaisesRegex(frappe.ValidationError, "at most ₹1,000"):
            self._generate(wo, 1_001)
        final = self._generate(wo, 1_000)
        self.assertEqual(self._stored(final["name"]).invoice_type, "FINAL")

    def test_paid_beyond_the_work_order_counts_only_up_to_it(self):
        wo = self._wo(paid=118_000)
        with self.assertRaisesRegex(frappe.ValidationError, "at most ₹1,00,000"):
            self._generate(wo, 100_001)
        with self.assertRaisesRegex(frappe.ValidationError, "at least ₹1,00,000"):
            self._generate(wo, 99_999)

    def test_the_screen_is_told_the_range_and_next_number(self):
        wo = self._wo_with_bills()
        state = get_generated_invoices(wo)
        self.assertEqual((state["min_amount"], state["max_amount"], state["next_ra_number"], state["fully_paid"]),
                         (30_000, 70_000, 3, False))
        self.assertNotIn("left", state)
        self.assertEqual([(r["ra_number"], r["status"]) for r in state["invoices"]],
                         [(2, "Voided"), (1, "Generated")])

    def test_an_amount_of_nothing_is_refused(self):
        wo = self._wo()
        for amount in (0, -5, None):
            with self.assertRaises(frappe.ValidationError, msg=amount):
                self._generate(wo, amount)

    def test_a_future_invoice_date_is_refused_and_today_is_not(self):
        wo = self._wo()
        with self.assertRaisesRegex(frappe.ValidationError, "future"):
            self._generate(wo, 1_000, invoice_date=add_days(today(), 1))
        self.assertEqual(self._stored(self._generate(wo, 1_000, invoice_date=today())["name"]).invoice_date,
                         getdate(today()))


class TestFinal(GeneratedInvoiceTestCase):
    """The type is never chosen: the invoice that brings what is billed to the WO amount is the FINAL."""

    def _type(self, record):
        return self._stored(record["name"]).invoice_type

    def test_the_invoice_that_reaches_the_work_order_amount_is_the_final(self):
        wo = self._wo(paid=40_000)
        self.assertEqual(self._type(self._generate(wo, 40_000)), "RA")
        final = self._generate(wo, 60_000)
        stored = self._stored(final["name"])
        self.assertEqual((stored.invoice_type, flt(stored.amount), stored.ra_number), ("FINAL", 60_000, 2))
        self.assertTrue(stored.invoice_no.endswith(wo[-5:]))
        self.assertNotIn("FINAL", stored.invoice_no)

    def test_one_that_stops_short_is_an_ra(self):
        wo = self._wo()
        self.assertEqual(self._type(self._generate(wo, 99_989)), "RA")

    def test_ten_rupees_short_is_still_the_final(self):
        wo = self._wo(paid=50_000)
        self._generate(wo, 50_000)
        self.assertEqual(self._type(self._generate(wo, 49_990)), "FINAL")

    def test_vendor_invoices_already_billed_count_towards_it(self):
        wo = self._wo(paid=100_000)
        self._vendor_invoice(wo, 70_000, "Approved")
        self._vendor_invoice(wo, 20_000, "Rejected")
        self.assertEqual(self._type(self._generate(wo, 30_000)), "FINAL")

    def test_a_work_order_not_fully_paid_may_take_the_final(self):
        """An invoice may bill ahead of payment, up to the WO amount (ADR-0040 Amdt C)."""
        wo = self._wo(paid=60_000)
        self.assertEqual(self._type(self._generate(wo, 100_000)), "FINAL")

    def test_the_screen_is_told_what_is_billed(self):
        wo = self._wo(paid=40_000)
        self._generate(wo, 40_000)
        state = get_generated_invoices(wo)
        self.assertEqual((state["billed"], state["min_amount"], state["max_amount"], state["has_final"]),
                         (40_000, 0, 60_000, False))
        self.assertNotIn("final_amount", state)

    def test_nothing_is_generated_after_final(self):
        wo = self._wo(paid=40_000)
        self._generate(wo, 40_000)
        self._generate(wo, 60_000)
        with self.assertRaisesRegex(frappe.ValidationError, "fully invoiced"):
            self._generate(wo, 1)
        self.assertTrue(get_generated_invoices(wo)["has_final"])

    def test_a_regenerated_final_prints_its_own_number(self):
        """A voided FINAL's number is never given again, so the next FINAL prints -2, and so on."""
        wo = self._wo(paid=99_995)
        first = self._generate(wo, 100_000)
        void_invoice(first["name"], "Wrong date")
        second = self._generate(wo, 100_000)
        void_invoice(second["name"], "Wrong amount")
        third = self._generate(wo, 99_995)
        numbers = [self._stored(r["name"]).invoice_no for r in (first, second, third)]
        self.assertEqual([n.split(wo[-5:])[-1] for n in numbers], ["", "-2", "-3"])

    def test_a_voided_final_frees_the_work_order_again(self):
        wo = self._wo()
        void_invoice(self._generate(wo, 100_000)["name"], "Wrong date")
        self.assertEqual(self._stored(self._generate(wo, 1_000)["name"]).ra_number, 2)

    def test_an_old_screen_that_still_sends_a_type_is_decided_by_the_amount(self):
        """A browser holding the old dialog sends `invoice_type`; the request still works and the type is
        the server's: FINAL sent with a part amount is an RA, RA sent with the rest is the FINAL."""
        wo = self._wo(paid=40_000)
        part = frappe.call(generate_invoice, work_order=wo, invoice_type="FINAL", amount=40_000)
        self.assertEqual(self._type(part), "RA")
        rest = frappe.call(generate_invoice, work_order=wo, invoice_type="RA", amount=60_000)
        self.assertEqual(self._type(rest), "FINAL")

    def test_with_nothing_left_any_amount_is_refused(self):
        wo = self._wo(paid=100_000)
        self._vendor_invoice(wo, 100_000, "Approved")
        with self.assertRaisesRegex(frappe.ValidationError, "at most ₹0"):
            self._generate(wo, 1)


class TestWhereAndWho(GeneratedInvoiceTestCase):
    def test_refused_on_a_gst_on_work_order_or_one_without_an_explicit_gst_off_flag(self):
        for gst in ("true", ""):
            wo = self._wo(gst=gst)
            with self.assertRaisesRegex(frappe.ValidationError, "GST", msg=gst):
                self._generate(wo, 1_000)
            self.assertFalse(frappe.db.exists(GI, {"work_order": wo}))

    def test_refused_on_a_work_order_that_is_not_approved_or_has_no_nirmaan_gst(self):
        for fields, message in (({"status": "Amendment"}, "Approved"), ({"project_gst": ""}, "Nirmaan GST")):
            wo = self._wo(**fields)
            with self.assertRaisesRegex(frappe.ValidationError, message):
                self._generate(wo, 1_000)

    def test_works_on_a_finalized_work_order(self):
        wo = self._wo(is_finalized=1)
        self.assertEqual(self._generate(wo, 1_000)["ra_number"], 1)

    def test_an_accountant_may_not_generate_or_void(self):
        wo = self._wo()
        name = self._generate(wo, 1_000)["name"]
        accountant = self._on_project(self._user(ACCOUNTANT))
        with self.assertRaises(frappe.PermissionError):
            self._as(accountant, self._generate, wo, 1_000)
        with self.assertRaises(frappe.PermissionError):
            self._as(accountant, void_invoice, name, "No")
        self.assertFalse(self._as(accountant, get_generated_invoices, wo)["can_generate"])
        self.assertEqual(frappe.db.count(GI, {"work_order": wo}), 1)
        self.assertEqual(self._stored(name).status, "Generated")

    def test_a_procurement_executive_generates_and_voids(self):
        wo = self._wo()
        procurement = self._on_project(self._user(PROCUREMENT))
        self.assertTrue(self._as(procurement, get_generated_invoices, wo)["can_generate"])
        name = self._as(procurement, self._generate, wo, 1_000)["name"]
        self._as(procurement, void_invoice, name, "Vendor asked for a new date")
        self.assertEqual((self._stored(name).status, self._stored(name).void_reason),
                         ("Voided", "Vendor asked for a new date"))

    def test_a_user_who_cannot_see_the_work_order_is_refused(self):
        wo = self._wo()
        procurement = self._user(PROCUREMENT)
        if not frappe.get_all("User Permission", filters={"user": procurement, "allow": "Projects"}, limit=1):
            self.skipTest("this procurement user is on every project")
        with self.assertRaises(frappe.PermissionError):
            self._as(procurement, self._generate, wo, 1_000)


class TestVoid(GeneratedInvoiceTestCase):
    def test_a_void_needs_a_reason(self):
        name = self._generate(self._wo(), 1_000)["name"]
        with self.assertRaisesRegex(frappe.ValidationError, "reason"):
            void_invoice(name, "  ")
        self.assertEqual(self._stored(name).status, "Generated")

    def test_only_an_invoice_not_yet_uploaded_is_voided(self):
        name = self._generate(self._wo(), 1_000)["name"]
        void_invoice(name, "Typo")
        with self.assertRaises(frappe.ValidationError):
            void_invoice(name, "Again")
        frappe.db.set_value(GI, name, "status", "Signed")
        with self.assertRaisesRegex(frappe.ValidationError, "Signed"):
            void_invoice(name, "After upload")


class TestNeverEdited(GeneratedInvoiceTestCase):
    def test_a_saved_change_to_its_figures_is_refused_even_for_administrator(self):
        name = self._generate(self._wo(), 1_000)["name"]
        for field, value in (("amount", 2_000), ("invoice_no", "INV-X"), ("ra_number", 9)):
            doc = frappe.get_doc(GI, name)
            doc.set(field, value)
            with self.assertRaisesRegex(frappe.ValidationError, "never edited", msg=field):
                doc.save()
        self.assertEqual(flt(self._stored(name).amount), 1_000)

    def test_it_is_made_only_by_generate_and_never_deleted_in_desk(self):
        """Desk's delete is refused even for Administrator and even for a Voided one: deleting is the app's."""
        wo = self._wo()
        with self.assertRaisesRegex(frappe.ValidationError, "Generate"):
            frappe.get_doc({"doctype": GI, "work_order": wo, "ra_number": 1, "invoice_type": "RA",
                            "amount": 1_000, "invoice_date": today(), "invoice_no": "INV-1"}).insert()
        live = self._generate(wo, 1_000)["name"]
        voided = self._generate(wo, 1_000)["name"]
        void_invoice(voided, "Typo")
        for name in (live, voided):
            with self.assertRaisesRegex(frappe.ValidationError, "Work Order page", msg=name):
                frappe.delete_doc(GI, name)
            self.assertTrue(frappe.db.exists(GI, name))


class TestPrint(GeneratedInvoiceTestCase):
    def _print(self, name):
        """The print's HTML, rendered inside a GET request as the WO page's download_pdf is: the format
        reads the vendor's bank account through a GET-only endpoint."""
        previous = getattr(frappe.local, "request", None)
        set_request(method="GET", path="/api/method/frappe.utils.print_format.download_pdf")
        try:
            return frappe.get_print(GI, name, print_format=api.PRINT_FORMAT, no_letterhead=1)
        finally:
            frappe.local.request = previous

    def test_the_print_shows_the_records_amount_and_number_titled_invoice(self):
        wo = self._wo()
        record = self._generate(wo, 12_345.5)
        html = self._print(record["name"])
        self.assertIn(record["invoice_no"], html)
        self.assertIn("12,345.50", html)
        self.assertIn("RA-1", html)
        self.assertIn(">INVOICE<", html.replace(" ", ""))
        self.assertNotIn("TAX INVOICE", html)

    def test_changing_the_print_link_changes_nothing(self):
        record = self._generate(self._wo(), 12_345.5)
        plain = self._print(record["name"])
        frappe.local.form_dict.update({"custom_amount": "99999", "custom_ra_no": "42", "custom_invoice_type": "Full"})
        self.addCleanup(lambda: [frappe.local.form_dict.pop(k, None) for k in ("custom_amount", "custom_ra_no", "custom_invoice_type")])
        tampered = self._print(record["name"])
        self.assertEqual(tampered, plain)
        self.assertNotIn("99,999", tampered)

    def test_printing_from_desk_is_off(self):
        self.assertFalse([p.role for p in frappe.get_meta(GI).permissions if p.get("print")])
        self.assertTrue(frappe.db.get_value("Print Format", "SR Invoice", "disabled"))


SCAN = "/private/files/signed-copy.pdf"


class SignedUploadTestCase(GeneratedInvoiceTestCase):
    def _vi(self, name):
        return frappe.db.get_value(GI, name, "vendor_invoice")

    def _invoice(self, vi):
        return frappe.db.get_value("Vendor Invoices", vi, ["document_type", "document_name", "invoice_no",
                                                           "invoice_date", "invoice_amount", "invoice_base_amount",
                                                           "invoice_gst_amount", "invoice_attachment", "status"],
                                   as_dict=True)

    def _uploaded(self, wo, amount=10_000):
        record = self._generate(wo, amount)
        upload_signed_copy(record["name"], SCAN)
        return record["name"]


class TestSignedUpload(SignedUploadTestCase):
    def test_the_upload_creates_one_vendor_invoice_for_its_figures_approved_by_the_system(self):
        # ADR-0050 decision 1: a signed copy is approved by the System at upload, so the record ends Approved.
        wo = self._wo()
        record = self._generate(wo, 12_345.5, invoice_date="2026-10-21")

        row = upload_signed_copy(record["name"], SCAN)

        self.assertEqual(row["status"], "Approved")
        invoices = frappe.get_all("Vendor Invoices", filters={"document_name": wo}, pluck="name")
        self.assertEqual(invoices, [self._vi(record["name"])])
        vi = self._invoice(invoices[0])
        self.assertEqual(
            (vi.document_type, vi.document_name, vi.invoice_no, getdate(vi.invoice_date), flt(vi.invoice_amount),
             flt(vi.invoice_base_amount), flt(vi.invoice_gst_amount), vi.status),
            (SR, wo, record["invoice_no"], getdate("2026-10-21"), 12_345.5, 12_345.5, 0, "Approved"),
        )
        self.assertEqual(frappe.db.get_value("Nirmaan Attachments", vi.invoice_attachment, "attachment"), SCAN)
        self.assertEqual(frappe.db.get_value(GI, record["name"], "signed_attachment"), vi.invoice_attachment)

    def test_a_signed_invoice_still_counts_once_against_the_limit(self):
        wo = self._wo()
        self._uploaded(wo, 10_000)
        self._pay(wo, 60_000)
        state = get_generated_invoices(wo)
        self.assertEqual((state["billed"], state["min_amount"], state["max_amount"]), (10_000, 50_000, 90_000))

    def test_it_cannot_be_uploaded_twice(self):
        wo = self._wo()
        name = self._uploaded(wo)
        with self.assertRaisesRegex(frappe.ValidationError, "already uploaded"):
            upload_signed_copy(name, "/private/files/another.pdf")
        self.assertEqual(frappe.db.count("Vendor Invoices", {"document_name": wo}), 1)

    def test_an_unknown_invoice_is_not_found(self):
        # Not a server error: the upload names a generated invoice that does not exist (deleted, or mistyped).
        with self.assertRaisesRegex(frappe.DoesNotExistError, "not found"):
            upload_signed_copy("WGI-NO-SUCH-RECORD", "/private/files/another.pdf")

    def test_a_voided_invoice_cannot_be_uploaded(self):
        name = self._generate(self._wo(), 1_000)["name"]
        void_invoice(name, "Typo")
        with self.assertRaisesRegex(frappe.ValidationError, "Voided"):
            upload_signed_copy(name, SCAN)

    def test_the_upload_needs_the_signed_copy(self):
        name = self._generate(self._wo(), 1_000)["name"]
        with self.assertRaisesRegex(frappe.ValidationError, "signed copy"):
            upload_signed_copy(name, "  ")
        self.assertEqual(self._stored(name).status, "Generated")

    # Who the "waiting for approval" notice reaches. Since ADR-0050 (decision 9) it is sent only for a signed
    # copy left Pending, and the upload approves every one, so these drive the notice itself.
    def _told_of_a_pending_copy(self, wo):
        record = frappe.get_doc(GI, self._generate(wo, 10_000)["name"])
        api._notify_accountants(frappe.get_doc(SR, wo), record)

    def test_accountants_on_the_project_are_told(self):
        wo = self._wo()
        accountant = self._on_project(self._user(ACCOUNTANT))
        self._told_of_a_pending_copy(wo)
        notes = frappe.get_all("Nirmaan Notifications", filters={"docname": wo, "recipient": accountant},
                               fields=["event_id"])
        self.assertEqual([n.event_id for n in notes], ["wo_invoice:signed_uploaded"])

    def test_an_accountant_on_no_project_sees_every_project_and_is_told(self):
        restricted = frappe.get_all("User Permission", filters={"allow": "Projects"}, pluck="user", distinct=True)
        accountant = frappe.db.get_value("Nirmaan Users", {"role_profile": ACCOUNTANT, "name": ("not in", restricted or [""])})
        if not accountant:
            self.skipTest("every Accountant on this site is put on projects")
        wo = self._wo()
        self._told_of_a_pending_copy(wo)
        self.assertTrue(frappe.db.exists("Nirmaan Notifications", {"docname": wo, "recipient": accountant}))

    def test_an_accountant_put_only_on_other_projects_is_not_told(self):
        accountant = self._user(ACCOUNTANT)
        other = self.fx.project()
        frappe.db.commit()
        self._on_project(accountant, other)
        wo = self._wo()
        self._told_of_a_pending_copy(wo)
        self.assertFalse(frappe.db.exists("Nirmaan Notifications", {"docname": wo, "recipient": accountant}))

    def test_a_procurement_executive_uploads_and_an_accountant_may_not(self):
        wo = self._wo()
        first, second = self._generate(wo, 1_000)["name"], self._generate(wo, 1_000)["name"]
        accountant = self._on_project(self._user(ACCOUNTANT))
        with self.assertRaises(frappe.PermissionError):
            self._as(accountant, upload_signed_copy, first, SCAN)
        self.assertEqual(self._stored(first).status, "Generated")

        procurement = self._on_project(self._user(PROCUREMENT))
        self.assertEqual(self._as(procurement, upload_signed_copy, second, SCAN)["status"], "Approved")


class TestTheUploadsVendorInvoiceIsFixed(SignedUploadTestCase):
    """The Vendor Invoice a signed upload creates carries the number and amount the vendor signed: nobody
    edits them, Admin included, and once rejected it stays rejected (its generated invoice is Voided)."""

    def _desk_save(self, user, vi, **changes):
        doc = frappe.get_doc("Vendor Invoices", vi)
        doc.update(changes)
        self._as(user, doc.save, ignore_permissions=True)

    def test_its_amount_number_and_date_are_never_changed(self):
        vi = self._vi(self._uploaded(self._wo(), 10_000))
        accountant = self._on_project(self._user(ACCOUNTANT))
        for user in (accountant, U):
            for changes in ({"invoice_amount": 9_000, "invoice_base_amount": 9_000}, {"invoice_no": "NEW-NO"},
                            {"invoice_date": "2026-01-01"}):
                with self.subTest(user=user, changes=changes):
                    with self.assertRaisesRegex(frappe.ValidationError, "signed copy of a generated invoice"):
                        self._desk_save(user, vi, **changes)
        self.assertEqual(flt(self._invoice(vi).invoice_amount), 10_000)

    def test_the_edit_dialog_is_refused_even_unchanged_so_the_signed_scan_stays(self):
        import json
        from nirmaan_stack.api.delivery_notes.update_invoice_data import update_invoice_data
        wo = self._wo()
        vi = self._vi(self._uploaded(wo, 10_000))
        row = self._invoice(vi)
        res = update_invoice_data(docname=wo, isSR=True, invoice_id=vi, invoice_attachment="/private/files/other.pdf",
                                  invoice_data=json.dumps({"invoice_no": row.invoice_no, "date": str(row.invoice_date),
                                                           "amount": 10_000, "base_amount": 10_000, "gst_amount": 0}))
        self.assertEqual(res["status"], 400, res)
        self.assertIn("signed copy of a generated invoice", res["message"])
        self.assertEqual(frappe.db.get_value("Nirmaan Attachments", row.invoice_attachment, "attachment"), SCAN)

    def test_a_rejected_one_stays_rejected(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        vi = self._vi(name)
        approve_vendor_invoice(vi, "Rejected", "Signature missing")
        for status in ("Pending", "Approved"):
            with self.subTest(status=status):
                with self.assertRaisesRegex(frappe.ValidationError, "Voided"):
                    self._desk_save(U, vi, status=status)
        self.assertEqual((self._invoice(vi).status, self._stored(name).status), ("Rejected", "Voided"))

    def test_the_upload_is_refused_once_the_work_order_is_gst_on(self):
        wo = self._wo()
        name = self._generate(wo, 1_000)["name"]
        frappe.db.set_value(SR, wo, "gst", "true")
        frappe.db.commit()
        with self.assertRaisesRegex(frappe.ValidationError, "GST-off"):
            upload_signed_copy(name, SCAN)
        self.assertEqual(self._stored(name).status, "Generated")
        self.assertEqual(frappe.db.count("Vendor Invoices", {"document_name": wo}), 0)


class TestApprovalMovesIt(SignedUploadTestCase):
    def _uploaded(self, wo, amount=10_000):
        """A signed copy left Pending: Add Invoice of a copy the AI found unsigned (ADR-0050 decision 1). Upload
        signed copy approves every one, so a person's decision is tested on this one."""
        name = self._generate(wo, amount)["name"]
        record = frappe.get_doc(GI, name)
        api.book_signed_copy(name, SCAN, {"invoice_no": record.invoice_no, "date": record.invoice_date,
                                          "amount": amount}, {"invoice_base_amount": amount, "invoice_gst_amount": 0},
                             signed=False)
        return name

    def _decide(self, name, action, reason=None):
        """Decide its Vendor Invoice the normal way, as an Accountant on the project."""
        if not getattr(self, "_accountant", None):
            self._accountant = self._on_project(self._user(ACCOUNTANT))
        result = self._as(self._accountant, approve_vendor_invoice, self._vi(name), action, reason)
        self.assertEqual(result["status"], 200, result)
        return result

    def test_approving_its_vendor_invoice_marks_it_approved_and_it_is_invoiced(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        self._decide(name, "Approved")
        self.assertEqual(self._stored(name).status, "Approved")
        self.assertEqual(flt(frappe.db.get_value(SR, wo, "amount_invoiced")), 10_000)
        self.assertEqual(get_generated_invoices(wo)["max_amount"], 90_000)

    def test_rejecting_its_vendor_invoice_voids_it_frees_its_amount_and_the_next_gets_a_new_ra(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        self._decide(name, "Rejected", "Signature missing")
        stored = self._stored(name)
        self.assertEqual(stored.status, "Voided")
        self.assertIn("Signature missing", stored.void_reason)
        self.assertEqual(get_generated_invoices(wo)["max_amount"], 100_000)
        self.assertEqual(self._generate(wo, 1_000)["ra_number"], 2)

    def test_rejecting_it_after_approval_voids_it_too(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        self._decide(name, "Approved")
        self._decide(name, "Rejected", "Wrong period")
        self.assertEqual(self._stored(name).status, "Voided")
        self.assertEqual(flt(frappe.db.get_value(SR, wo, "amount_invoiced")), 0)

    def test_deleting_its_vendor_invoice_deletes_it_frees_its_amount_and_its_number(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        vi = self._vi(name)
        result = delete_invoice_entry(wo, isSR=True, invoice_id=vi)
        self.assertEqual(result["status"], 200, result)
        self.assertFalse(frappe.db.exists("Vendor Invoices", vi))
        self.assertFalse(frappe.db.exists(GI, name))
        self.assertEqual(get_generated_invoices(wo)["max_amount"], 100_000)
        self.assertEqual(self._generate(wo, 1_000)["ra_number"], 1)

    def test_an_approved_one_is_deleted_by_admin_only_and_takes_its_generated_invoice(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        self._decide(name, "Approved")
        vi = self._vi(name)
        refused = self._as(self._accountant, delete_invoice_entry, wo, isSR=True, invoice_id=vi)
        self.assertEqual(refused["status"], 403, refused)
        self.assertTrue(frappe.db.exists(GI, name))
        self.assertEqual(delete_invoice_entry(wo, isSR=True, invoice_id=vi)["status"], 200)
        self.assertFalse(frappe.db.exists(GI, name))
        self.assertEqual(flt(frappe.db.get_value(SR, wo, "amount_invoiced")), 0)

    def test_deleting_a_rejected_one_takes_its_voided_generated_invoice(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        vi = self._vi(name)
        self._decide(name, "Rejected", "Signature missing")
        self.assertEqual(self._stored(name).status, "Voided")
        self.assertEqual(delete_invoice_entry(wo, isSR=True, invoice_id=vi)["status"], 200)
        self.assertFalse(frappe.db.exists(GI, name))
        self.assertEqual(self._generate(wo, 1_000)["ra_number"], 1)

    def test_deleting_the_finals_invoice_lets_the_work_order_generate_again(self):
        wo = self._wo(paid=100_000)
        name = self._uploaded(wo, 100_000)
        self.assertEqual(self._stored(name).invoice_type, "FINAL")
        self.assertTrue(get_generated_invoices(wo)["blocked"])
        self.assertEqual(delete_invoice_entry(wo, isSR=True, invoice_id=self._vi(name))["status"], 200)
        state = get_generated_invoices(wo)
        self.assertEqual((state["has_final"], state["blocked"], state["min_amount"], state["max_amount"]),
                         (False, None, 100_000, 100_000))
        again = self._generate(wo, 100_000)
        self.assertEqual((again["ra_number"], again["invoice_no"].split(wo[-5:])[-1]), (1, ""))

    def test_deleting_it_from_desk_takes_its_generated_invoice_too(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        frappe.delete_doc("Vendor Invoices", self._vi(name), force=True)
        self.assertFalse(frappe.db.exists(GI, name))


class TestDelete(SignedUploadTestCase):
    """Admin deletes a Voided generated invoice in the app; that frees its number (ADR-0040 Amdt B): the
    next number is one above the highest still held, a gap below it is not filled."""

    def test_deleting_the_highest_gives_its_number_again(self):
        """RA-1, RA-2 voided and deleted: the next is RA-2 again, under the same record name."""
        wo = self._wo()
        self._generate(wo, 1_000)
        highest = self._generate(wo, 1_000)["name"]
        void_invoice(highest, "Wrong amount")
        self.assertTrue(get_generated_invoices(wo)["can_delete"])
        self.assertEqual(delete_generated_invoice(highest), {"name": highest})
        self.assertFalse(frappe.db.exists(GI, highest))
        self.assertTrue(frappe.db.exists("Deleted Document", {"deleted_doctype": GI, "deleted_name": highest}))
        state = get_generated_invoices(wo)
        again = self._generate(wo, 1_000)
        self.assertEqual((state["next_ra_number"], again["ra_number"], again["name"]), (2, 2, highest))
        self.assertTrue(again["invoice_no"].endswith(f"{wo[-5:]}-RA-2"))

    def test_a_void_kept_holds_its_number(self):
        """RA-1, RA-2 voided (not deleted): the next is RA-3."""
        wo = self._wo()
        self._generate(wo, 1_000)
        void_invoice(self._generate(wo, 1_000)["name"], "Wrong amount")
        self.assertEqual(self._generate(wo, 1_000)["ra_number"], 3)

    def test_a_gap_below_the_highest_is_not_filled(self):
        """RA-1 voided and deleted, RA-2 kept: the next is RA-3."""
        wo = self._wo()
        first = self._generate(wo, 1_000)["name"]
        self._generate(wo, 1_000)
        void_invoice(first, "Typo")
        delete_generated_invoice(first)
        self.assertEqual(self._generate(wo, 1_000)["ra_number"], 3)

    def test_only_a_voided_one_is_deleted(self):
        wo = self._wo()
        generated = self._generate(wo, 1_000)["name"]
        uploaded = self._uploaded(wo, 1_000)   # approved by the System at upload (ADR-0050 decision 1)
        for name, status in ((generated, "Generated"), (uploaded, "Approved")):
            with self.assertRaisesRegex(frappe.ValidationError, status, msg=name):
                delete_generated_invoice(name)
            self.assertTrue(frappe.db.exists(GI, name))

    def test_only_an_admin_deletes(self):
        wo = self._wo()
        name = self._generate(wo, 1_000)["name"]
        void_invoice(name, "Typo")
        procurement = self._on_project(self._user(PROCUREMENT))
        self.assertFalse(self._as(procurement, get_generated_invoices, wo)["can_delete"])
        with self.assertRaises(frappe.PermissionError):
            self._as(procurement, delete_generated_invoice, name)
        self.assertTrue(frappe.db.exists(GI, name))

    def test_a_deleted_voided_final_frees_the_bare_number(self):
        wo = self._wo(paid=100_000)
        first = self._generate(wo, 100_000)["name"]
        void_invoice(first, "Wrong date")
        delete_generated_invoice(first)
        second = self._generate(wo, 100_000)
        self.assertEqual(self._stored(second["name"]).invoice_type, "FINAL")
        self.assertTrue(second["invoice_no"].endswith(wo[-5:]))
        self.assertEqual(second["ra_number"], 1)

    def test_after_ras_a_deleted_final_frees_its_slot_and_the_next_final_is_bare(self):
        """RA-1, RA-2, FINAL voided and deleted: the next RA is RA-3; the next FINAL is the bare number."""
        wo = self._wo()
        self._generate(wo, 30_000)
        self._generate(wo, 30_000)
        final = self._generate(wo, 40_000)
        self.assertEqual((self._stored(final["name"]).invoice_type, final["ra_number"]), ("FINAL", 3))
        void_invoice(final["name"], "Wrong date")
        delete_generated_invoice(final["name"])
        self.assertEqual(get_generated_invoices(wo)["next_ra_number"], 3)
        again = self._generate(wo, 40_000)
        self.assertEqual((again["ra_number"], again["invoice_no"].split(wo[-5:])[-1]), (3, ""))

    def test_after_a_voided_final_kept_the_next_ra_skips_its_slot(self):
        """RA-1, RA-2, FINAL voided (kept): the FINAL holds slot 3, so the next RA is RA-4 (owner, 2026-10-30)."""
        wo = self._wo()
        self._generate(wo, 30_000)
        self._generate(wo, 30_000)
        void_invoice(self._generate(wo, 40_000)["name"], "Wrong date")
        self.assertEqual(self._generate(wo, 10_000)["ra_number"], 4)

    def test_a_voided_one_from_a_rejected_upload_is_deleted_and_its_invoice_stays(self):
        wo = self._wo()
        name = self._uploaded(wo, 10_000)
        vi = self._vi(name)
        approve_vendor_invoice(vi, "Rejected", "Signature missing")
        delete_generated_invoice(name)
        self.assertFalse(frappe.db.exists(GI, name))
        self.assertEqual(frappe.db.get_value("Vendor Invoices", vi, "status"), "Rejected")
        # The Rejected Vendor Invoice still reads "…-RA-1" but bills nothing, so it holds no number.
        self.assertEqual(self._generate(wo, 1_000)["ra_number"], 1)
