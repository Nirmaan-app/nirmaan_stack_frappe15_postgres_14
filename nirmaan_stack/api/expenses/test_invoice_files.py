# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Several picked invoice files joined into one PDF for the shared Upload Invoice dialog (owner, 2026-12-03):
`api/expenses/invoice_files.join_invoice_files` and `services/joined_invoice.py`, then the joined PDF saved through a
screen's own save (the Credit Card attach, the Payment Done Upload / Edit Inv) as one uploaded file would be.

DB tests: `bench --site <site> run-tests --module nirmaan_stack.api.expenses.test_invoice_files`. Each test makes its own
statement, expenses and users (`CardInvoiceCase`) and purges them after itself; the storage app is replaced by
`_Storage` (fake URLs, raw File rows, every File it made deleted by name), so nothing reaches the cloud bucket.
"""

import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from nirmaan_stack.api.expenses.card_invoices import attach_card_invoice
from nirmaan_stack.api.expenses.invoice_files import join_invoice_files
from nirmaan_stack.api.expenses.paid_invoice import set_paid_expense_invoice
from nirmaan_stack.api.expenses.test_card_invoices import NPE, PROCUREMENT, CardInvoiceCase
from nirmaan_stack.api.outflow_import.test_skip_row import ACCOUNTANT, OUTSIDER
from nirmaan_stack.services import joined_invoice
from nirmaan_stack.services.expense_bills import BILL_DOCTYPE
from nirmaan_stack.services.joined_invoice import (
    MAX_INVOICE_FILES,
    join_problem,
    joined_invoice_name,
    joined_size_problem,
)
from nirmaan_stack.services.reimbursements.receipts import is_mergeable

MB = 1024 * 1024


def _pdf(pages: int = 1) -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (60, 90), "white").save(out, format="PNG")
    return out.getvalue()


def _pages(content: bytes) -> int:
    from pypdf import PdfReader

    return len(PdfReader(io.BytesIO(content)).pages)


class _Storage:
    """Stands in for the storage app: bytes by URL, stored files as fake-URL File rows (owned by the session user, as
    a real store is), deletes as raw row deletes (recorded). Every File row it makes is listed in `made`."""

    def __init__(self):
        self.content: dict[str, bytes] = {}
        self.made: list[str] = []
        self.deleted: list[str] = []
        self.stored: list[str] = []

    def fetch(self, url):
        return self.content.get(url)

    def store_file(self, fname, content, dt, dn, df=None, is_private=1, **_):
        url = f"/api/method/invoice_files_test/{frappe.generate_hash(length=8)}/{fname}"
        doc = frappe.get_doc({
            "doctype": "File", "file_name": fname, "file_url": url, "is_private": 1,
            "attached_to_doctype": dt, "attached_to_name": dn, "attached_to_field": df,
        })
        doc.db_insert()
        self.content[url] = content
        self.made.append(doc.name)
        self.stored.append(doc.name)
        return SimpleNamespace(name=doc.name, file_url=url)

    def delete_files(self, filters):
        names = frappe.get_all("File", filters=filters, pluck="name")
        for name in names:
            frappe.db.delete("File", {"name": name})
        self.deleted.extend(names)
        return len(names)

    def loose(self, owner: str, file_name: str, content: bytes) -> str:
        """A file `owner` uploaded that nothing holds yet; returns its URL. Inserted AS the uploader: `db_insert`
        stamps the session user as owner."""
        url = f"/api/method/invoice_files_test/{frappe.generate_hash(length=8)}/{file_name}"
        doc = frappe.get_doc({"doctype": "File", "file_name": file_name, "file_url": url, "is_private": 1})
        current = frappe.session.user
        frappe.set_user(owner)
        try:
            doc.db_insert()
        finally:
            frappe.set_user(current)
        frappe.db.commit()
        self.content[url] = content
        self.made.append(doc.name)
        return url

    def purge(self):
        frappe.db.rollback()
        if self.made:
            frappe.db.delete("File", {"name": ["in", self.made]})
            frappe.db.commit()


class JoinCase(CardInvoiceCase):
    def setUp(self):
        super().setUp()
        self.storage = _Storage()
        self.addCleanup(self.storage.purge)
        self.addCleanup(self._purge_expense_files)
        for target, fake in (
            ("fetch_attachment_content", self.storage.fetch),
            ("store_file", self.storage.store_file),
            ("delete_files", self.storage.delete_files),
        ):
            p = patch.object(joined_invoice, target, fake)
            p.start()
            self.addCleanup(p.stop)
        self.spend = self._expense(self.statement)

    def _purge_expense_files(self):
        """Any File left pointing at this test's own expenses."""
        frappe.db.rollback()
        if self.expenses:
            frappe.db.delete("File", {"attached_to_doctype": NPE, "attached_to_name": ["in", self.expenses]})
            frappe.db.commit()

    def _loose(self, owner: str, *files: tuple[str, bytes]) -> list[str]:
        return [self.storage.loose(owner, name, content) for name, content in files]

    def _join(self, user, urls, **target):
        return self._as(user, join_invoice_files, urls, **target)["file_url"]

    def _file(self, url):
        return frappe.db.get_value(
            "File", {"file_url": url},
            ["name", "file_name", "owner", "attached_to_doctype", "attached_to_name", "attached_to_field"],
            as_dict=True,
        )

    def _alive(self, urls) -> int:
        return frappe.db.count("File", {"file_url": ["in", urls]})


class TestJoining(JoinCase):
    def test_pdfs_and_a_photo_are_joined_in_order_into_one_pdf_filed_under_the_expense(self):
        urls = self._loose("Administrator", ("ticket.pdf", _pdf(2)), ("pass.png", _png()), ("gst.pdf", _pdf(1)))
        joined = self._join("Administrator", urls, doctype=NPE, docname=self.spend)

        self.assertEqual(_pages(self.storage.content[joined]), 4)
        file = self._file(joined)
        self.assertEqual(
            (file.file_name, file.attached_to_doctype, file.attached_to_name, file.attached_to_field),
            (f"{self.spend}-invoice.pdf", NPE, self.spend, "invoice_attachment"),
        )
        self.assertEqual(self._alive(urls), 0, "the uploads are deleted once the joined PDF is stored")
        self.assertFalse(frappe.db.get_value(NPE, self.spend, "invoice_attachment"), "the screen's own save sets it")

    def test_with_no_expense_the_joined_pdf_stays_loose_and_the_callers(self):
        user = self.users.make(ACCOUNTANT)
        urls = self._loose(user, ("a.pdf", _pdf()), ("b.jpg", _png()))
        joined = self._join(user, urls)
        file = self._file(joined)
        self.assertEqual((file.owner, file.attached_to_doctype), (user, None))
        self.assertEqual(_pages(self.storage.content[joined]), 2)

    def test_the_credit_card_attach_saves_the_joined_pdf_as_its_invoice(self):
        urls = self._loose("Administrator", ("a.pdf", _pdf()), ("b.pdf", _pdf()))
        joined = self._join("Administrator", urls, doctype=NPE, docname=self.spend)
        self._as(self.users.make(PROCUREMENT), attach_card_invoice, self.spend, joined)
        self.assertEqual(frappe.db.get_value(NPE, self.spend, "invoice_attachment"), joined)
        bills = frappe.get_all(BILL_DOCTYPE, {"expense": self.spend, "is_latest": 1}, pluck="bill_file")
        self.assertEqual(bills, [joined])
        self.assertEqual(frappe.db.count("File", {"attached_to_name": self.spend}), 1, "no second File is minted")
        self.assertNotIn(self.spend, self._queue())

    def test_the_payment_done_save_files_a_loose_joined_pdf_under_the_expense(self):
        user = self.users.make(ACCOUNTANT)
        urls = self._loose(user, ("a.pdf", _pdf()), ("b.png", _png()))
        joined = self._join(user, urls)
        self._as(user, set_paid_expense_invoice, NPE, self.spend, joined, "INV-9", "2026-09-11")
        self.assertEqual(frappe.db.get_value(NPE, self.spend, "invoice_attachment"), joined)
        file = self._file(joined)
        self.assertEqual((file.attached_to_doctype, file.attached_to_name), (NPE, self.spend))

    def test_payment_done_names_a_loose_joined_pdf_after_its_expense_without_write_permission(self):
        # Payment Done's user (e.g. HR) may not write the expense: the name is only a name, so no write check runs,
        # and the PDF stays loose and the caller's until the screen's own save files it.
        user = self.users.make(OUTSIDER)
        urls = self._loose(user, ("a.pdf", _pdf()), ("b.png", _png()))
        joined = self._join(user, urls, name_for=self.spend)
        file = self._file(joined)
        self.assertEqual(
            (file.file_name, file.owner, file.attached_to_doctype, file.attached_to_name),
            (f"{self.spend}-invoice.pdf", user, None, None),
        )
        self.assertEqual(self._alive(urls), 0, "the uploads are deleted once the joined PDF is stored")

    def test_a_bad_name_for_a_loose_join_is_made_safe(self):
        user = self.users.make(ACCOUNTANT)
        urls = self._loose(user, ("a.pdf", _pdf()), ("b.pdf", _pdf()))
        joined = self._join(user, urls, name_for="../../private/x y")
        self.assertEqual(self._file(joined).file_name, "private-x-y-invoice.pdf")


class TestTheChecks(JoinCase):
    def _refused(self, pattern, urls, user="Administrator", exc=frappe.ValidationError, discarded=False, **target):
        """Refused with `pattern`, nothing stored. `discarded`: the join got as far as the caller's own uploads, so
        they are deleted, and the delete holds after the refusal's rollback (owner, 2026-12-03); else none is."""
        target = target or {"doctype": NPE, "docname": self.spend}
        self.assertRaisesRegex(exc, pattern, self._join, user, urls, **target)
        frappe.db.rollback()
        self.assertEqual(self.storage.stored, [], "nothing may be stored before every check passed")
        if discarded:
            self.assertEqual(self._alive(urls), 0, "a refused join leaves none of its uploads behind")
            self.assertEqual(len(self.storage.deleted), len(urls))
        else:
            self.assertEqual(self.storage.deleted, [], "no file may be deleted before the uploads are known")

    def test_one_file_is_not_joined(self):
        self._refused("Pick two or more files to join.", self._loose("Administrator", ("a.pdf", _pdf())), discarded=True)

    def test_a_file_that_is_not_a_pdf_or_a_photo_is_refused_by_name(self):
        urls = self._loose("Administrator", ("bill.pdf", _pdf()), ("budget.xlsx", b"PK\x03\x04"))
        self._refused(
            "budget.xlsx can't be joined into the PDF. Remove it, or upload a PDF or a photo instead.", urls, discarded=True
        )

    def test_a_damaged_file_is_refused_by_name(self):
        urls = self._loose("Administrator", ("bill.pdf", _pdf()), ("scan.pdf", b"not a pdf at all"))
        self._refused("scan.pdf isn't a PDF or a picture that can be read", urls, discarded=True)

    def test_a_file_that_cannot_be_read_back_is_refused(self):
        urls = self._loose("Administrator", ("bill.pdf", _pdf()), ("scan.pdf", _pdf()))
        self.storage.content.pop(urls[1])
        self._refused("scan.pdf couldn't be read. Upload it again.", urls, discarded=True)

    def test_a_joined_pdf_over_25_mb_is_refused_with_its_size(self):
        urls = self._loose("Administrator", ("a.pdf", _pdf()), ("b.pdf", _pdf()))
        with patch.object(joined_invoice, "merge_to_pdf", lambda parts: b"%" * (25 * MB + 1)):
            self._refused(
                r"The joined PDF is 25\.1 MB\. It must be 25 MB or less\. Remove a few files and save again\.",
                urls, discarded=True,
            )

    def test_a_joined_pdf_of_exactly_25_mb_is_kept(self):
        urls = self._loose("Administrator", ("a.pdf", _pdf()), ("b.pdf", _pdf()))
        with patch.object(joined_invoice, "merge_to_pdf", lambda parts: b"%" * (25 * MB)):
            self.assertTrue(self._join("Administrator", urls, doctype=NPE, docname=self.spend))

    def test_more_than_20_files_are_refused(self):
        urls = self._loose("Administrator", *[(f"page-{n}.pdf", _pdf()) for n in range(MAX_INVOICE_FILES + 1)])
        self._refused("Attach at most 20 files to one invoice.", urls)

    def test_another_users_upload_and_an_attached_file_are_refused(self):
        user = self.users.make(ACCOUNTANT)
        mine = self._loose(user, ("scan.pdf", _pdf()))
        theirs = self._loose("Administrator", ("bill.pdf", _pdf()))
        self._refused("A file couldn't be found. Upload it again.", mine + theirs, user=user, doctype=None)
        frappe.db.set_value("File", {"file_url": mine[0]}, "attached_to_doctype", NPE)
        frappe.db.commit()
        self._refused("A file couldn't be found", mine + self._loose(user, ("c.pdf", _pdf())), user=user, doctype=None)

    def test_joining_onto_an_expense_needs_write_permission_on_it(self):
        user = self.users.make(OUTSIDER)
        urls = self._loose(user, ("a.pdf", _pdf()), ("b.pdf", _pdf()))
        self._refused("", urls, user=user, exc=frappe.PermissionError)

    def test_only_an_expense_ledger_may_be_named(self):
        urls = self._loose("Administrator", ("a.pdf", _pdf()), ("b.pdf", _pdf()))
        self._refused("is not an expense ledger", urls, doctype="Procurement Orders", docname="PO/1")


class TestTheRules(unittest.TestCase):
    """The pure refusals (`services/joined_invoice.py`), with the Reimbursements `is_mergeable` as the predicate."""

    def test_two_to_20_pdfs_and_pictures_join_and_anything_else_is_named(self):
        self.assertIsNone(join_problem(["a.PDF", "b.jpeg", "c.png", "d.webp"], is_mergeable))
        self.assertEqual(join_problem(["a.pdf"], is_mergeable), "Pick two or more files to join.")
        self.assertEqual(
            join_problem(["a.pdf", "rates.csv", "x.xlsx"], is_mergeable),
            "rates.csv can't be joined into the PDF. Remove it, or upload a PDF or a photo instead.",
        )
        self.assertIn("IMG_1.HEIC", join_problem(["a.pdf", "IMG_1.HEIC"], is_mergeable) or "")
        self.assertIsNone(join_problem(["p.pdf"] * MAX_INVOICE_FILES, is_mergeable))
        self.assertEqual(join_problem(["p.pdf"] * (MAX_INVOICE_FILES + 1), is_mergeable),
                         "Attach at most 20 files to one invoice.")

    def test_the_joined_size_is_at_most_25_mb_and_a_refusal_never_reads_25_0(self):
        self.assertIsNone(joined_size_problem(25 * MB))
        self.assertIn("is 25.1 MB", joined_size_problem(25 * MB + 1) or "")
        self.assertIn("is 27.4 MB", joined_size_problem(int(27.35 * MB)) or "")

    def test_a_joined_invoice_is_named_after_its_expense_made_safe_for_a_file_name(self):
        self.assertEqual(joined_invoice_name("NPE-0042"), "NPE-0042-invoice.pdf")
        self.assertEqual(joined_invoice_name("PE/2026/0007"), "PE-2026-0007-invoice.pdf")
        self.assertEqual(joined_invoice_name("../../etc/x y"), "etc-x-y-invoice.pdf")
        self.assertEqual(len(joined_invoice_name("N" * 500) or ""), 140 + len("-invoice.pdf"))
        for nothing in (None, "", "///", "..", "   "):
            self.assertIsNone(joined_invoice_name(nothing), nothing)
