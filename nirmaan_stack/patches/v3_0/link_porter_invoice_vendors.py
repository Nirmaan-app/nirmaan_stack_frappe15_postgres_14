# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Link a Vendor to every Porter Invoice checked before #1822 (spec #1812 stories 51-52, owner ruling 2026-12-04).

#1822 links a Porter Invoice's Vendor only when the Porter invoice check takes a Queued invoice, so an invoice
checked before it has none. This gives each Porter Invoice with no Vendor the one the check would give it, by the
same writer (`porter_validation.link_porter_vendor`, through `vendor_by_gstin.resolve_vendor`): the Vendor of any
type holding its Porter GSTIN, else a new Expense Vendor named as its statement names Porter's billing entity (the
statement's GSTIN is trusted). A GSTIN the resolver does not accept links none. An invoice that already has a
Vendor is left as it is.

RAW `set_value` with `modified` untouched, as the check writes it: nothing derives anything from the field, and
Porter Invoice has no doc_events. Each invoice is committed on its own (the writer commits); a failure is logged by
the writer and leaves that invoice with none, and the rest go on.

IDEMPOTENT: a second run finds only invoices whose GSTIN names no Vendor, and links them to none again.
"""

import frappe

from nirmaan_stack.api.outflow_import.porter_validation import link_porter_vendor

INVOICE_DOCTYPE = "Porter Invoice"


def execute():
    """The patch: every Porter Invoice with no Vendor, then the count linked."""
    linked, left = link_porter_invoice_vendors()
    print(f"Porter Invoices given a Vendor: {linked}; left with none (no Vendor can be found or made): {left}")


def link_porter_invoice_vendors(names: list[str] | None = None) -> tuple[int, int]:
    """Link the Vendor of each Porter Invoice with none (only those of `names` when given), oldest first. Returns
    (how many were linked, how many still have none)."""
    scope = "AND name IN %(names)s" if names is not None else ""
    invoices = frappe.db.sql(
        f"""SELECT name, porter_gstin, billing_entity FROM "tab{INVOICE_DOCTYPE}"
            WHERE COALESCE(vendor, '') = '' {scope} ORDER BY creation, name""",
        {"names": tuple(names or ("",))},
        as_dict=True,
    )
    for invoice in invoices:
        link_porter_vendor(invoice)
    left = frappe.db.count(
        INVOICE_DOCTYPE, {"name": ["in", [i.name for i in invoices] or [""]], "vendor": ["is", "not set"]}
    )
    return len(invoices) - left, left
