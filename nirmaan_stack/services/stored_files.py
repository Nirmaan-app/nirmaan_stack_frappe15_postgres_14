# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Storing bytes our code holds as a `File`, and deleting uploaded `File`s without deleting bytes another
`File` still serves. CODING_STANDARDS § Storing an uploaded File, § Deleting an uploaded File.

`store_file` is the one way this app writes bytes it holds (a downloaded bill, a merged PDF, a statement
read off the request) as a File; `services/test_stored_files_guard` refuses Frappe's legacy
`frappe.utils.file_manager.save_file` anywhere else, because that helper wrote the bytes to disk itself
and then inserted a File whose own `before_insert` wrote them again under a suffixed name. Only the second
copy is the one `file_url` names, so only it was uploaded and removed by the storage app, and the first
stayed on the server's disk with no File row: 1,301 orphans from one Cashbook import on 2026-11-07.

The storage app keys a stored object by `content_hash` (`frappe_gcp_attachment` `delete_from_cloud`, the
`File` `on_trash` hook), with no check for other File rows: the same PDF uploaded twice is ONE stored
object behind two File rows, and trashing either through the document layer removes the bytes the other
still serves. `delete_files` is used by the TDS datasheet delete (`api/tds/submit.delete_row_datasheet`),
the Porter import's Discard (`api/outflow_import/porter_discard`) and every expense delete
(`integrations/controllers/expense_files`).
"""

import urllib.parse

import frappe
from frappe.utils.file_manager import check_max_file_size


class StoredFileMissing(frappe.ValidationError):
    """A File's bytes could not be read: the row is gone, or its bytes are gone from disk or the bucket."""


def store_file(fname: str, content: bytes | str, dt: str | None = None, dn: str | None = None, *,
               df: str | None = None, is_private: int = 1):
    """Store `content` as a File named `fname`, attached to `dt` / `dn` (its field `df`) when given, and return
    the File. The File writes the bytes to disk ONCE, in its own `before_insert`; the storage app's
    `after_insert` hook then uploads that file, rewrites `file_url` on the row and on the returned doc, commits,
    and removes the local copy.

    ⚠️ NOT ROLLBACK-ABLE: the hook commits inside the call, so every refusal runs before it.

    The size limit is the legacy helper's (`site_config` `max_file_size`, else 10 MB), kept so no caller
    accepts a file it refused before; the File's own limit is looser (System Settings, else 25 MB).
    """
    check_max_file_size(content)
    doc = frappe.get_doc(
        {
            "doctype": "File",
            "file_name": fname,
            "content": content,
            "is_private": is_private,
            "attached_to_doctype": dt,
            "attached_to_name": dn,
            "attached_to_field": df,
        }
    )
    doc.insert(ignore_permissions=True)
    return doc


def copy_file(file_name: str, dt: str | None = None, dn: str | None = None, *, df: str | None = None,
              is_private: int = 1):
    """A new File holding a copy of the bytes File `file_name` stores, owned by the session user, attached to
    `dt` / `dn` (its field `df`) when given, else to nothing, and return it. Raises `StoredFileMissing` when the
    File or its bytes are gone.

    A copy, never a second File row on the same stored object: deleting either File through the document layer
    removes the object it points at (see `delete_files`), so a shared one would vanish from under the other
    owner. Used by Import TDS from Other Project (`api/tds/import_rows`) and the TDS Stakeholder logo pick.

    ⚠️ NOT ROLLBACK-ABLE, as `store_file`.
    """
    source = frappe.db.get_value("File", file_name, ["file_name", "file_url"], as_dict=True)
    if not source:
        raise StoredFileMissing(f"File {file_name} not found.")
    return store_file(source.file_name, read_stored_bytes(file_name), dt, dn, df=df, is_private=is_private)


def read_stored_bytes(file_name: str) -> bytes:
    """The bytes File `file_name` stores: from the bucket when its URL names a storage key, else from local disk
    (a dev env keeps uploads there). Raises `StoredFileMissing` when they cannot be read."""
    file_url = frappe.db.get_value("File", file_name, "file_url") or ""
    key = urllib.parse.parse_qs(urllib.parse.urlparse(file_url).query).get("key")
    try:
        if key:
            from frappe_gcp_attachment.controller import S3Operations  # noqa: PLC0415

            return S3Operations().read_file_from_s3(key[0])["Body"].read()
        content = frappe.get_doc("File", file_name).get_content()
        # `get_content` hands back text when the bytes decode as UTF-8; the copy keeps the bytes.
        return content.encode() if isinstance(content, str) else content
    except Exception as exc:
        raise StoredFileMissing(f"The bytes of File {file_name} could not be read: {exc}") from exc


def delete_files(filters: dict) -> int:
    """Delete every `File` matching `filters`. Returns how many File rows went.

    A File whose `content_hash` another File shares loses only its record, by a raw delete that skips the
    storage hook on purpose; the last File of a hash is trashed through the document layer, which removes
    its bytes. Files are taken one at a time, so two Files of the same hash in `filters` leave the bytes
    to the second, which then deletes them.

    ⚠️ No rollback restores storage: call this LAST, after every other write of the transaction. The one
    exception is an expense's own Files, deleted from its `after_delete` hook where Frappe's `remove_all`
    would trash them at the same point anyway (`integrations/controllers/expense_files`).
    """
    files = frappe.get_all("File", filters=filters, fields=["name", "content_hash"], order_by="name asc")
    for file in files:
        shared = file.content_hash and frappe.db.exists(
            "File", {"content_hash": file.content_hash, "name": ["!=", file.name]}
        )
        if shared:
            frappe.db.delete("File", {"name": file.name})
        else:
            frappe.delete_doc("File", file.name, ignore_permissions=True)
    return len(files)


def reattach_files(
    from_doctype: str,
    from_name: str,
    to_doctype: str,
    to_name: str,
    *,
    except_url: str | None = None,
    field_url: str | None = None,
    field: str | None = None,
) -> None:
    """Every `File` attached to `from_doctype` `from_name` becomes attached to `to_doctype` `to_name`, so deleting
    the first record deletes none of them (Move's replaced Expense and its bills, #1757, #1762; a sent-back Internal
    Transfer record's proof, #1762). `except_url`: a file URL whose rows stay where they are (Porter's shared invoice
    PDF). `field_url` / `field`: the row of that URL is attached to that field of the new record.

    ⚠️ RAW, AND THAT IS THE POINT. `frappe.delete_doc` deletes every `File` attached to a record through the
    document layer, and the storage app's `on_trash` then deletes the stored object. Re-pointing the row keeps the
    object and its storage key (fixed at insert); `File` has no hook on these fields and nothing is derived from them.
    """
    frappe.db.sql(
        """UPDATE "tabFile" SET attached_to_doctype = %s, attached_to_name = %s,
               attached_to_field = CASE WHEN file_url = %s THEN %s ELSE attached_to_field END
           WHERE attached_to_doctype = %s AND attached_to_name = %s
             AND file_url IS DISTINCT FROM %s""",
        (to_doctype, to_name, field_url, field, from_doctype, from_name, except_url),
    )
