# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""An expense invoice from several files joined into one PDF (owner, 2026-12-02 / 12-03).

Every screen that opens the shared Upload Invoice dialog (`UpdateInvoiceDetailsDialog.tsx`) lets a person pick up to
20 files in the Reimbursements receipts picker: Pending Invoices Upload -> Credit Card and Cashbook, the Non Project
Expenses page's Record / Edit Invoice, and Payments -> Payment Done's Upload / Edit Inv. One file is uploaded and saved
as before. Two or more are uploaded loose and joined here, in order, into ONE PDF, which the dialog then saves through
that screen's own save exactly as it would one uploaded file. So every screen keeps its own rules (who may attach, the
Expense bill and its reading, Paid-only, the required number and date); this module adds only the join.

The checks are the Reimbursements receipts' (`reimbursements/receipts.py`): at most 20 files, each one the caller
uploaded and nothing holds yet, each a PDF or a picture (`is_mergeable`), each readable and joinable (`merge_to_pdf`).
One differs: Reimbursements keeps a spreadsheet separate on the claim, but an expense has one invoice file, so here it
is refused. One is added: the joined PDF is at most 25 MB. Every check runs before anything is stored, since
`store_file` commits inside its call (CODING_STANDARDS § Reading uploaded file bytes). The uploads are deleted last,
once the joined PDF is stored (`stored_files.delete_files`), and also when the join is refused, so a refusal leaves
nothing behind (the dialog uploads the files again on the next save).

`join_problem` and `joined_size_problem` are pure; the frontend twin is `utils/expenses/joinedInvoice.ts`.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable

import frappe

from nirmaan_stack.api.pdf_helper.pdf_merger_api import fetch_attachment_content
from nirmaan_stack.services.reimbursements.receipts import is_mergeable, merge_to_pdf
from nirmaan_stack.services.stored_files import delete_files, store_file

EXPENSE_DOCTYPES = ("Project Expenses", "Non Project Expenses")
INVOICE_FIELD = "invoice_attachment"

MAX_INVOICE_FILES = 20
MAX_JOINED_INVOICE_BYTES = 25 * 1024 * 1024
TOO_FEW_INVOICE_FILES = "Pick two or more files to join."
TOO_MANY_INVOICE_FILES = f"Attach at most {MAX_INVOICE_FILES} files to one invoice."
INVOICE_FILE_NOT_FOUND = "A file couldn't be found. Upload it again."


def join_problem(file_names: list[str], joinable: Callable[[str], bool]) -> str | None:
    """Why these picked files can't be joined into one invoice PDF, or None: fewer than 2, more than
    `MAX_INVOICE_FILES`, or a file `joinable` says is not a PDF or a picture (by its name: `receipts.is_mergeable`)."""
    if len(file_names) < 2:
        return TOO_FEW_INVOICE_FILES
    if len(file_names) > MAX_INVOICE_FILES:
        return TOO_MANY_INVOICE_FILES
    for name in file_names:
        if not joinable(name):
            return f"{name} can't be joined into the PDF. Remove it, or upload a PDF or a photo instead."
    return None


def joined_size_problem(size: int) -> str | None:
    """Why a joined invoice PDF of `size` bytes is too big, or None. The size shown is rounded UP to 0.1 MB, so a
    refused file never reads as 25.0 MB."""
    if size <= MAX_JOINED_INVOICE_BYTES:
        return None
    shown = math.ceil(size * 10 / (1024 * 1024)) / 10
    return f"The joined PDF is {shown:.1f} MB. It must be 25 MB or less. Remove a few files and save again."


def joined_invoice_name(expense: str | None) -> str | None:
    """`<expense>-invoice.pdf`, the joined PDF's file name on every screen, with the expense name made safe for a file
    name (any run of characters other than letters, digits, `_` and `-` becomes one `-`; at most 140 kept), or None
    when nothing safe is left (the caller then names it generically)."""
    safe = re.sub(r"[^A-Za-z0-9_-]+", "-", expense or "").strip("-")[:140].strip("-")
    return f"{safe}-invoice.pdf" if safe else None


def join_uploaded_files(
    file_urls: list[str],
    user: str,
    doctype: str | None = None,
    docname: str | None = None,
    name_for: str | None = None,
) -> str:
    """Join `user`'s loose uploads at `file_urls`, in order, into one private PDF and return its URL; then delete the
    uploads. With `doctype` / `docname` (an expense) the PDF is filed under that expense's invoice field, as an upload
    made against it is; without, it stays loose and owned by `user`, as an upload made with no record is (the Payment
    Done tab's, which its own save then files under the expense). `name_for` names a loose PDF after its expense
    (`joined_invoice_name`) and nothing more. The caller checks who may do which. Commits."""
    files = _uploaded_files(file_urls, user)
    content = b""
    problem = join_problem([f.file_name for f in files], is_mergeable)
    if not problem:
        try:
            content = merge_to_pdf([(f.file_name, _read(f)) for f in files])
        except ValueError as e:
            problem = f"{e} Remove it, or upload a PDF or a photo instead."
        except frappe.ValidationError as e:  # `_read`: a file that can't be read back
            problem = str(e)
    problem = problem or joined_size_problem(len(content))
    if problem:
        # Refused: the uploads are the caller's own loose copies and the dialog uploads them again on the next
        # save, so none is left behind (owner, 2026-12-03). Committed before the refusal, which rolls back.
        _discard(files)
        frappe.throw(problem)

    name = joined_invoice_name(docname or name_for) or f"invoice-{frappe.generate_hash(length=6)}.pdf"
    saved = store_file(name, content, None, None, is_private=1)
    frappe.db.commit()
    if doctype and docname:
        _file_under(saved.name, doctype, docname)
    # The storage hook rewrites `file_url` on insert, so read it back.
    joined_url = frappe.db.get_value("File", saved.name, "file_url")
    frappe.db.commit()
    delete_files({"name": ["in", [f.name for f in files]]})
    frappe.db.commit()
    return joined_url


def _file_under(file_name: str, doctype: str, docname: str) -> None:
    """Point the stored File at the expense's invoice field, as an upload made against it would have been
    (`outflow_import/cashbook_bills._attach_file`'s shape). Raw (`set_value`, no doc_events): our only File hooks run
    `before_insert`, which this File is past. The expense's own field is written by the screen's save."""
    frappe.db.set_value(
        "File",
        file_name,
        {"attached_to_doctype": doctype, "attached_to_name": docname, "attached_to_field": INVOICE_FIELD},
        update_modified=False,
    )


def _uploaded_files(file_urls: list[str], user: str) -> list:
    """The Files behind `file_urls`, in order: each uploaded by `user` and attached to nothing yet (the picker uploads
    them loose, as the Reimbursements Raise dialog does)."""
    if len(file_urls) > MAX_INVOICE_FILES:
        frappe.throw(TOO_MANY_INVOICE_FILES)
    files = []
    for url in file_urls:
        row = frappe.db.get_value(
            "File",
            {"file_url": url, "owner": user, "attached_to_doctype": ["is", "not set"]},
            ["name", "file_name", "file_url"],
            as_dict=True,
        )
        if not row:
            frappe.throw(INVOICE_FILE_NOT_FOUND)
        files.append(row)
    return files


def _read(file) -> bytes:
    content = fetch_attachment_content(file.file_url)
    if not content:
        raise frappe.ValidationError(f"{file.file_name} couldn't be read. Upload it again.")
    return content


def _discard(files: list) -> None:
    """Delete a refused join's uploads and commit: `delete_files` removes stored bytes no rollback restores, so its
    row deletes must be committed too, before the refusal rolls the request back (`cashbook_bills.store_or_discard`)."""
    frappe.db.rollback()
    delete_files({"name": ["in", [f.name for f in files]]})
    frappe.db.commit()
