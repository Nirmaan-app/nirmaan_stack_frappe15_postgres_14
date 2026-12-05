# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The Audit View report: every order, invoice and payment in a date range, project and non-project in one table.

    nirmaan_stack.api.reports.audit_view.get_audit_view_rows                        (GET)
        tab="orders" | "invoices" | "payments",
        from_date="2026-04-01" | None, to_date="2027-03-31" | None   (each bound optional, inclusive)
        -> orders:   [{against: "PO"|"WO", id, project, project_name, vendor, vendor_name, vendor_code, date,
                       excl_gst, gst, incl_gst, total_invoiced}, ...]           (project data only)
        -> invoices: [{report_type, against: "PO"|"WO"|"Project Expense"|"Non-Project Expense", id, invoice_no,
                       project, project_name, vendor, vendor_name, vendor_code, vendor_gst, vendor_pan, billing_gst,
                       expense_type, description, date, created_on, invoice_excl_gst, invoice_gst,
                       invoice_amount, order_date, invoice_url}, ...]
        -> payments: [{report_type, against, id, project, project_name, vendor, vendor_name, vendor_code, expense_type,
                       description,
                       date, utr, amount_paid, tds, net_paid, is_gst_payment, order_date}, ...]
        `report_type` is "Project data" (PO, WO, Project Expense) or "Non Project data" (Non-Project Expense): the
        table's first column, which replaced the old Report Type select (owner 2026-12-02).
        `description` is an expense's own description (None on a PO / WO row): the table's Against column
        shows it in place of the expense's record name, as the Payments page does. `expense_type` of a
        non-project expense made from a reimbursement claim (no type of its own) reads "Reimbursement".
        `vendor_code` is the vendor record's Vendor Code (`services/vendor_code.py`), on every tab; None with no
        vendor or a vendor with no GSTIN (owner 2026-12-05).
        sorted by date (blank last), then id. Every row carries every key of its tab, None where it does
        not apply; money is float, dates are "YYYY-MM-DD".

    nirmaan_stack.api.reports.audit_view.get_audit_view_summary                     (GET)
        from_date, to_date as above
        -> {"orders": {count, incl_gst, total_invoiced},
            "invoices": {count, invoice_amount},
            "payments": {count, amount_paid, tds, net_paid}}
        the sums of exactly the rows `get_audit_view_rows` returns for the same arguments.

What each tab reads (owner-confirmed):

* Orders (project only), dated by `creation`: POs not Inactive / Cancelled / Merged, and Approved Work
  Orders. A WO's value before GST is its `work_order_items` (quantity x rate,
  `services/work_order_gst.items_value`); with no items it is `total_amount` / 1.18 when GST is on.
* Invoices, dated by invoice date: Approved Vendor Invoices on a PO / WO (credit notes are stored negative and
  kept so), and Paid Project and Non Project Expenses with an invoice date and a non-blank invoice ref. Per row
  (owner 2026-12-02):
  - `invoice_amount` is the invoice incl GST. `invoice_excl_gst` / `invoice_gst` are the base and GST typed on
    upload; an old invoice with both left at 0 (before Sep 2026 they were optional) has neither: None, shown
    "—". Nothing is worked out from the PO / WO (owner chose this). An expense has no split: None.
  - `vendor_gst` / `vendor_pan`: the vendor's record (None with no vendor).
  - `billing_gst`: Nirmaan's own GST the invoice is billed to, by its Project GST name (Noida / Gurugram /
    Bengaluru), from `billing_gstin`: a PO / WO's own Project GST, else its project's, else Bengaluru; a
    Project Expense its project's, else Bengaluru; a Non-Project Expense always Bengaluru.
  - `created_on`: the day the invoice / expense record was made (`invoice_date` is the date on the bill).
* Payments, dated by payment date: Paid Project Payments on a PO / WO, and Paid Project and Non Project
  Expenses. Net Paid is
  Amount Paid + TDS (owner's formula). TDS is ALL the tax of the payment's Payment TDS Deduction, Vendor-
  borne (withheld) and Company-borne (paid on top) alike (owner 2026-11-20), read through the one source of
  recorded tax, `payment_tds.paid_borne_tds_sql`; never the legacy `Project Payments.tds` box. An expense
  has no TDS.

The Orders tab is project data only: a non-project expense has no order.

For Admin and Accountants only (`services/role_profiles.AUDIT_VIEW_PROFILES`), checked here: this is the
enforcement boundary, as the reads below skip user permissions.
"""

import frappe
from frappe import _
from frappe.utils import create_batch, flt, getdate

from nirmaan_stack.services import payment_tds
from nirmaan_stack.services.role_profiles import assert_audit_view_access
from nirmaan_stack.services.work_order_gst import GST_RATE, gst_is_on, items_value

PO = "Procurement Orders"
WO = "Service Requests"
AGAINST = {PO: "PO", WO: "WO"}
PROJECT_EXPENSE = "Project Expense"
NON_PROJECT_EXPENSE = "Non-Project Expense"

TABS = ("orders", "invoices", "payments")
#: The Report Type column: a Non-Project Expense is "Non Project data", everything else "Project data".
PROJECT_DATA = "Project data"
NON_PROJECT_DATA = "Non Project data"
#: What the report calls a non-project expense made from a reimbursement claim: it has no expense type.
REIMBURSEMENT_TYPE = "Reimbursement"
#: PO statuses that are not a live order.
PO_EXCLUDED_STATUSES = ("Inactive", "Cancelled", "Merged")
#: Child-table rows are read `parent IN (...)` in batches this size (no parent index on Postgres).
CHILD_BATCH = 2000
#: The Bengaluru Project GST (its GSTIN is the record name): the billing GST when nothing else names one.
DEFAULT_BILLING_GSTIN = "29ABFCS9095N1Z9"

ORDER_KEYS = ("against", "id", "project", "project_name", "vendor", "vendor_name", "vendor_code", "date",
              "excl_gst", "gst", "incl_gst", "total_invoiced")
INVOICE_KEYS = ("report_type", "against", "id", "invoice_no", "project", "project_name", "vendor", "vendor_name",
                "vendor_code", "vendor_gst", "vendor_pan", "billing_gst", "expense_type", "description", "date",
                "created_on", "invoice_excl_gst", "invoice_gst", "invoice_amount", "order_date", "invoice_url")
PAYMENT_KEYS = ("report_type", "against", "id", "project", "project_name", "vendor", "vendor_name", "vendor_code",
                "expense_type",
                "description", "date", "utr", "amount_paid", "tds", "net_paid", "is_gst_payment", "order_date")


@frappe.whitelist(methods=["GET"])
def get_audit_view_rows(tab: str, from_date: str | None = None, to_date: str | None = None) -> list[dict]:
    """One tab of the Audit View, project and non-project rows together, between the two optional, inclusive dates."""
    assert_audit_view_access(frappe.session.user)
    return _rows(tab, _bound(from_date), _bound(to_date))


@frappe.whitelist(methods=["GET"])
def get_audit_view_summary(from_date: str | None = None, to_date: str | None = None) -> dict:
    """The count and totals of each tab, summed from the same rows `get_audit_view_rows` returns."""
    assert_audit_view_access(frappe.session.user)
    start, end = _bound(from_date), _bound(to_date)
    invoices = _rows("invoices", start, end)
    payments = _rows("payments", start, end)
    orders = _rows("orders", start, end)
    return {
        "orders": _totals(orders, "incl_gst", "total_invoiced", by="incl_gst"),
        "invoices": _totals(invoices, "invoice_amount", by="invoice_amount"),
        "payments": _totals(payments, "amount_paid", "tds", "net_paid", by="net_paid"),
    }


# ── selection ────────────────────────────────────────────────────────────────


def _rows(tab, start, end):
    if tab not in TABS:
        frappe.throw(_("Unknown tab {0}.").format(tab), frappe.ValidationError)
    sources = {
        "orders": (_po_orders, _wo_orders),
        "invoices": (_vendor_invoices, _project_expense_invoices, _non_project_expense_invoices),
        "payments": (_order_payments, _project_expense_payments, _non_project_expense_payments),
    }[tab]
    keys = {"orders": ORDER_KEYS, "invoices": INVOICE_KEYS, "payments": PAYMENT_KEYS}[tab]
    rows = [dict.fromkeys(keys) | row for source in sources for row in source(start, end)]
    if "report_type" in keys:
        for row in rows:
            row["report_type"] = report_type(row["against"])
    _fill_names(rows)
    _fill_vendor_codes(rows)
    if tab == "invoices":
        _fill_invoice_parties(rows)
    rows.sort(key=lambda r: (r["date"] is None, r["date"] or "", r["id"] or ""))
    return rows


def _po_orders(start, end):
    pos = frappe.get_all(
        PO,
        filters=[["status", "not in", PO_EXCLUDED_STATUSES], *_creation_between(start, end)],
        fields=["name", "creation", "project", "project_name", "vendor", "vendor_name", "amount",
                "tax_amount", "total_amount", "amount_invoiced"],
    )
    return [
        {"against": "PO", "id": po.name, "project": po.project, "project_name": po.project_name,
         "vendor": po.vendor, "vendor_name": po.vendor_name, "date": _day(po.creation),
         "excl_gst": flt(po.amount), "gst": flt(po.tax_amount), "incl_gst": flt(po.total_amount),
         "total_invoiced": flt(po.amount_invoiced)}
        for po in pos
    ]


def _wo_orders(start, end):
    wos = frappe.get_all(
        WO,
        filters=[["status", "=", "Approved"], *_creation_between(start, end)],
        fields=["name", "creation", "project", "vendor", "total_amount", "gst", "amount_invoiced"],
    )
    items = _work_order_items([wo.name for wo in wos])
    rows = []
    for wo in wos:
        incl = flt(wo.total_amount)
        if wo.name in items:
            excl = flt(items_value(items[wo.name]), 2)
        else:
            excl = flt(incl / (1 + GST_RATE), 2) if gst_is_on(wo.gst) else incl
        rows.append({
            "against": "WO", "id": wo.name, "project": wo.project, "vendor": wo.vendor,
            "date": _day(wo.creation), "excl_gst": excl, "gst": flt(incl - excl, 2), "incl_gst": incl,
            "total_invoiced": flt(wo.amount_invoiced),
        })
    return rows


def _vendor_invoices(start, end):
    invoices = frappe.get_all(
        "Vendor Invoices",
        filters=[["status", "=", "Approved"], ["document_type", "in", (PO, WO)],
                 *_date_between("invoice_date", start, end)],
        fields=["document_type", "document_name", "invoice_no", "project", "vendor", "invoice_date", "creation",
                "invoice_amount", "invoice_base_amount", "invoice_gst_amount", "invoice_attachment"],
    )
    orders = _order_info(invoices)
    # The invoice file lives on its Nirmaan Attachments record; one batched lookup for all of them.
    files = _names("Nirmaan Attachments", "attachment", {inv.invoice_attachment for inv in invoices})
    rows = []
    for inv in invoices:
        order = orders.get((inv.document_type, inv.document_name), {})
        excl, gst = typed_split(inv.invoice_base_amount, inv.invoice_gst_amount)
        rows.append({
            "against": AGAINST[inv.document_type], "id": inv.document_name, "invoice_no": inv.invoice_no,
            "project": inv.project, "vendor": inv.vendor, "date": _day(inv.invoice_date),
            "created_on": _day(inv.creation), "invoice_excl_gst": excl, "invoice_gst": gst,
            "invoice_amount": flt(inv.invoice_amount), "order_date": order.get("date"),
            # The order's own Project GST for now; `_fill_invoice_parties` turns it into the billing GST name.
            "billing_gst": order.get("project_gst"),
            "invoice_url": files.get(inv.invoice_attachment) or None,
        })
    return rows


def _project_expense_invoices(start, end):
    return _expense_invoices("Project Expenses", PROJECT_EXPENSE, start, end)


def _non_project_expense_invoices(start, end):
    return _expense_invoices("Non Project Expenses", NON_PROJECT_EXPENSE, start, end)


def _extra_fields(doctype):
    """A project expense's project and vendor; a non-project expense's reimbursement claim link."""
    return ["projects", "vendor"] if doctype == "Project Expenses" else ["reimbursement"]


def _expense_type(e):
    """The expense's type. A non-project expense made from an approved reimbursement claim has none (the claim
    carries the category), so the report names it "Reimbursement": label only, nothing is stored."""
    if e.type:
        return e.type
    return REIMBURSEMENT_TYPE if e.get("reimbursement") else None


def _expense_invoices(doctype, against, start, end):
    """Paid expenses that carry an invoice: an invoice date and a non-blank invoice ref."""
    expenses = frappe.get_all(
        doctype,
        filters=[["status", "=", "Paid"], *_date_between("invoice_date", start, end)],
        fields=["name", "type", "description", "invoice_date", "invoice_ref", "amount", "invoice_attachment",
                "creation", *_extra_fields(doctype)],
    )
    return [
        {"against": against, "id": e.name, "invoice_no": e.invoice_ref.strip(), "project": e.get("projects"),
         "vendor": e.get("vendor"), "expense_type": _expense_type(e), "description": _text(e.description),
         "date": _day(e.invoice_date), "created_on": _day(e.creation),
         "invoice_amount": flt(e.amount), "invoice_url": e.invoice_attachment or None}
        for e in expenses
        if e.invoice_date and (e.invoice_ref or "").strip()  # `"is", "set"` on a Date breaks on Postgres
    ]


def _order_payments(start, end):
    payments = frappe.get_all(
        "Project Payments",
        filters=[["status", "=", "Paid"], ["document_type", "in", (PO, WO)],
                 *_date_between("payment_date", start, end)],
        fields=["name", "document_type", "document_name", "project", "vendor", "payment_date", "utr", "amount",
                "is_gst_payment"],
    )
    orders = _order_info(payments)
    recorded = _recorded_tds({p.name for p in payments})
    rows = []
    for p in payments:
        amount, tds = flt(p.amount), recorded.get(p.name, 0.0)
        rows.append({
            "against": AGAINST[p.document_type], "id": p.document_name, "project": p.project,
            "vendor": p.vendor, "date": _day(p.payment_date), "utr": p.utr, "amount_paid": amount,
            "tds": tds, "net_paid": flt(amount + tds, 2), "is_gst_payment": bool(p.is_gst_payment),
            "order_date": orders.get((p.document_type, p.document_name), {}).get("date"),
        })
    return rows


def _recorded_tds(names: set) -> dict:
    """`{payment: its recorded tax}` for the given Paid payments: Vendor-borne + Company-borne, from their Payment
    TDS Deduction through `payment_tds.paid_borne_tds_sql` (the shared source: a PO payment still stored gross
    counts no tax on top). A payment with no deduction is absent. Batched like `_names`."""
    found = {}
    for batch in create_batch(sorted(n for n in names if n), CHILD_BATCH):
        rows = frappe.db.sql(
            f"""
            SELECT t.project_payment, t.vendor_borne_tds, t.company_borne_tds
            FROM ({payment_tds.paid_borne_tds_sql()}) t
            WHERE t.project_payment IN %(names)s
            """,
            {"names": tuple(batch)},
            as_dict=True,
        )
        found.update({r.project_payment: flt(flt(r.vendor_borne_tds) + flt(r.company_borne_tds), 2) for r in rows})
    return found


def _project_expense_payments(start, end):
    return _expense_payments("Project Expenses", PROJECT_EXPENSE, start, end)


def _non_project_expense_payments(start, end):
    return _expense_payments("Non Project Expenses", NON_PROJECT_EXPENSE, start, end)


def _expense_payments(doctype, against, start, end):
    expenses = frappe.get_all(
        doctype,
        filters=[["status", "=", "Paid"], *_date_between("payment_date", start, end)],
        fields=["name", "type", "description", "payment_date", "payment_ref", "amount", *_extra_fields(doctype)],
    )
    return [
        {"against": against, "id": e.name, "project": e.get("projects"), "vendor": e.get("vendor"),
         "expense_type": _expense_type(e), "description": _text(e.description), "date": _day(e.payment_date),
         "utr": e.payment_ref,
         "amount_paid": flt(e.amount), "tds": None, "net_paid": flt(e.amount), "is_gst_payment": False}
        for e in expenses
    ]


# ── lookups ──────────────────────────────────────────────────────────────────


def _work_order_items(names):
    """{Work Order: [its `work_order_items` rows]}, read in batches of `parent IN (...)`."""
    items = {}
    for batch in create_batch(names, CHILD_BATCH):
        for row in frappe.get_all(
            "Work Order Items",
            filters={"parenttype": WO, "parentfield": "work_order_items", "parent": ["in", batch]},
            fields=["parent", "quantity", "rate"],
        ):
            items.setdefault(row.parent, []).append(row)
    return items


def _order_info(rows):
    """{(doctype, order): {"date": its creation date, "project_gst": its own Project GST (GSTIN) or None}} for the
    PO / WO each row is against."""
    info = {}
    for doctype in (PO, WO):
        names = list({r.document_name for r in rows if r.document_type == doctype and r.document_name})
        for batch in create_batch(names, CHILD_BATCH):
            for name, creation, project_gst in frappe.get_all(
                doctype, filters={"name": ["in", batch]}, fields=["name", "creation", "project_gst"], as_list=True
            ):
                info[(doctype, name)] = {"date": _day(creation), "project_gst": _text(project_gst)}
    return info


def _fill_invoice_parties(rows):
    """Fill each invoice row's vendor GST / PAN (from the Vendors record) and turn its `billing_gst` (the order's
    own GSTIN, or None) into the name of the Project GST it is billed to (`billing_gstin`). A GSTIN with no
    Project GST record shows as the GSTIN itself."""
    vendors = {}
    for batch in create_batch(sorted({r["vendor"] for r in rows if r["vendor"]}), CHILD_BATCH):
        for name, gst, pan in frappe.get_all(
            "Vendors", filters={"name": ["in", batch]}, fields=["name", "vendor_gst", "vendor_pan"], as_list=True
        ):
            vendors[name] = (_text(gst), _text(pan))
    project_gstins = _names("Projects", "project_gst", {r["project"] for r in rows if r["project"]})
    for row in rows:
        row["vendor_gst"], row["vendor_pan"] = vendors.get(row["vendor"], (None, None))
        row["billing_gst"] = billing_gstin(row["against"], row["billing_gst"], project_gstins.get(row["project"]))
    gst_names = _names("Project GST", "gst_name", {r["billing_gst"] for r in rows})
    for row in rows:
        row["billing_gst"] = _text(gst_names.get(row["billing_gst"])) or row["billing_gst"]


def _fill_names(rows):
    """Fill a blank project / vendor name from the Projects / Vendors record."""
    projects = _names("Projects", "project_name", {r["project"] for r in rows if not r["project_name"]})
    vendors = _names("Vendors", "vendor_name", {r["vendor"] for r in rows if not r["vendor_name"]})
    for row in rows:
        row["project_name"] = row["project_name"] or projects.get(row["project"])
        row["vendor_name"] = row["vendor_name"] or vendors.get(row["vendor"])


def _fill_vendor_codes(rows):
    """Each row's Vendor Code, read from its Vendors record (set there from the GSTIN on every save); None with no
    vendor or a blank code."""
    codes = _names("Vendors", "vendor_code", {r["vendor"] for r in rows if r["vendor"]})
    for row in rows:
        row["vendor_code"] = _text(codes.get(row["vendor"]))


def _names(doctype: str, field: str, names: set) -> dict:
    """{name: field} for `names`, in batches: one `IN (...)` of thousands of names (every invoice's
    attachment under the ALL range) trips sqlparse's 10,000-token cap."""
    names = [n for n in names if n]
    found = {}
    for batch in create_batch(names, CHILD_BATCH):
        found.update(frappe.get_all(doctype, filters={"name": ["in", batch]}, fields=["name", field], as_list=True))
    return found


# ── rules ────────────────────────────────────────────────────────────────────


def billing_gstin(against: str, order_gstin: str | None, project_gstin: str | None) -> str:
    """The GSTIN of Nirmaan's own Project GST an invoice is billed to (owner 2026-12-02). A Non-Project Expense is
    always Bengaluru. A PO / WO uses the Project GST picked on the order, else its project's, else Bengaluru;
    a Project Expense (no order) its project's, else Bengaluru."""
    if against == NON_PROJECT_EXPENSE:
        return DEFAULT_BILLING_GSTIN
    return _text(order_gstin) or _text(project_gstin) or DEFAULT_BILLING_GSTIN


def report_type(against: str) -> str:
    """The Report Type column: "Non Project data" for a Non-Project Expense, "Project data" for a PO, WO or
    Project Expense."""
    return NON_PROJECT_DATA if against == NON_PROJECT_EXPENSE else PROJECT_DATA


def typed_split(base, gst) -> tuple[float | None, float | None]:
    """An invoice's (excl GST, GST) as typed on upload, or (None, None) when neither was typed: both are optional on
    invoices before Sep 2026 and then left at 0. A typed GST of 0 with a base (a WO with GST off) is kept."""
    if not flt(base) and not flt(gst):
        return None, None
    return flt(base), flt(gst)


# ── helpers ──────────────────────────────────────────────────────────────────


def _bound(value):
    """A "YYYY-MM-DD" bound, or None for no bound. A malformed date is refused."""
    return str(getdate(value)) if value else None


def _date_between(field, start, end):
    return ([[field, ">=", start]] if start else []) + ([[field, "<=", end]] if end else [])


def _creation_between(start, end):
    return _date_between(
        "creation", start and f"{start} 00:00:00", end and f"{end} 23:59:59.999999"
    )


def _text(value):
    """A trimmed text value, or None when blank."""
    return (value or "").strip() or None


def _day(value):
    return str(getdate(value)) if value else None


def _totals(rows, *fields, by):
    """Count and sums of `fields`, plus `by_against`: the tab's headline figure (`by`) per Against
    (PO / WO / Project Expense / Non-Project Expense), for the tab card's type-mix bar."""
    by_against = {}
    for r in rows:
        by_against[r["against"]] = by_against.get(r["against"], 0) + flt(r[by])
    return {
        "count": len(rows),
        **{f: flt(sum(flt(r[f]) for r in rows), 2) for f in fields},
        "by_against": {k: flt(v, 2) for k, v in by_against.items()},
    }
