# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""The TDS a Work Order payment WILL have withheld when it is approved: the preview the requester and
the Work Order page show before approval (#1541, spec #1528 stories 55-61).

⚠️ "TDS" HERE IS **TAX DEDUCTED AT SOURCE**, not the Technical Data Sheet (`TDS Items`, ...).

⚠️ A FORECAST, NEVER A RECORD. Nothing here writes: the deduction is created only at approval, by
`payment_tds.record_deduction`, from the vendor's rate as it stands that day. The preview uses the same
pieces that function uses, so the two cannot disagree on the day they run:
  * the rate: `payment_tds.vendor_rate` (the vendor's rate TODAY; a rate edited between request and
    approval moves the preview with it -- owner ruling X3-A);
  * who bears it: `payment_tds.is_company_borne` (the category rule) -- Company keeps the payment whole;
  * the tax and whether one is written at all: `payment_tds.tds_on` and `is_withholdable`;
  * which payments are taxed: `DEDUCTIBLE_PARENTS`, never a GST payment.

⚠️ EXCEPT A WORK ORDER CHEQUE (ADR-0035 Amendment D): its approval takes the tax from the cheque, not the
rate (`cheque_figures`, the rule `payment_tds._record_cheque_deduction` records), and so does its preview.

The browser computes none of this (`frontend/src/pages/ProjectPayments/hooks/useTdsForecast.ts` asks).
"""

import frappe
from frappe.utils import cint, flt

from nirmaan_stack.services import payment_tds, settlement
from nirmaan_stack.services.cheques.payment_rules import tds_left_off_cheque

#: The payments the Work Order page previews: waiting for an approval, so no tax is taken yet. An
#: Approved / Paid payment carries its real deduction (`payment_tds.order_deductions`); a Rejected one
#: is not waiting for anything.
WAITING_STATUSES = (settlement.STATUS_REQUESTED, settlement.STATUS_CEO_PENDING)


def request_amount_as_stored(amount) -> float:
    """The amount a new payment request stores (`create_payment_request_for_service`): the typed figure
    rounded to the rupee. Approval taxes the stored figure, so the preview of a typed amount is taken on
    this too."""
    return round(flt(amount))


def figures(gross, rate, company_borne: bool) -> dict | None:
    """`{rate, tds, vendor_gets, borne_by}` for a deduction of `rate` % on `gross`, or None when no row
    would be written (`payment_tds.is_withholdable`). Pure. `vendor_gets` is what the payment will be
    after approval: the gross less the tax, or the whole gross when the company pays the tax on top."""
    gross = flt(gross)
    tds = payment_tds.tds_on(gross, rate)
    if not payment_tds.is_withholdable(gross, tds):
        return None
    return {
        "rate": flt(rate),
        "tds": tds,
        "vendor_gets": gross if company_borne else flt(gross - tds, 2),
        "borne_by": payment_tds.BORNE_BY_COMPANY if company_borne else payment_tds.BORNE_BY_VENDOR,
    }


def cheque_figures(gross, cheque_amount, rate) -> dict | None:
    """`figures` for a Work Order payment on a cheque Request Payment made (ADR-0035 Amendment D, rule 2):
    what its approval records, so the approve dialogs and the Work Order page show what approval does. Pure.

    * the cheque left something off the request -> that gap, borne by the VENDOR, and the vendor gets the
      cheque (₹30,000 on a ₹29,400 cheque -> ₹600 at 2%), whatever `rate` is;
    * the cheque is the whole request -> the payment stays whole and the tax at `rate` is the COMPANY's
      (a Misc / Transport Work Order, a request that chose Company, or a vendor with no rate at the
      request); None when the vendor has no rate (`rate` None).
    """
    left_off = tds_left_off_cheque(gross, cheque_amount)
    if left_off:
        return {
            "rate": left_off[1],
            "tds": left_off[0],
            "vendor_gets": flt(flt(gross) - left_off[0], 2),
            "borne_by": payment_tds.BORNE_BY_VENDOR,
        }
    return figures(gross, rate, True) if rate is not None else None


def _cheque_amounts(names) -> dict:
    """`{payment: cheque line amount}` for the Work Order cheque payments among `names` whose approval
    takes the TDS from the cheque (`payment_mode.wo_cheque_amounts`). Local import: the cheques service
    imports the TDS module."""
    from nirmaan_stack.services.cheques.payment_mode import wo_cheque_amounts

    return wo_cheque_amounts(names)


class Lookups:
    """The vendor rates and company-borne answers one call reads, each once (a bulk forecast of many
    payments asks the same vendor and order again and again)."""

    def __init__(self):
        self._rates, self._borne = {}, {}

    def rate(self, vendor):
        """`payment_tds.vendor_rate(vendor)`, read once per vendor."""
        if vendor not in self._rates:
            self._rates[vendor] = payment_tds.vendor_rate(vendor)
        return self._rates[vendor]

    def company_borne(self, document_type, document_name):
        """`payment_tds.is_company_borne` of one order, read once per order."""
        order = (document_type, document_name)
        if order not in self._borne:
            self._borne[order] = payment_tds.is_company_borne(document_type, document_name)
        return self._borne[order]


def forecast(document_type: str, document_name: str, vendor: str | None, gross, *, gst_payment: bool = False,
             lookups: Lookups | None = None) -> dict | None:
    """The forecast (`figures`) for one payment of `gross` from `vendor` on an order, or None when its
    approval would withhold nothing: a GST payment, an order that takes no deductions, a vendor with no
    rate, or nothing to withhold from. `lookups` shares the rate and category reads across calls."""
    if gst_payment or (document_type or "").strip() not in payment_tds.DEDUCTIBLE_PARENTS:
        return None
    lookups = lookups or Lookups()
    rate = lookups.rate(vendor)
    if rate is None:
        return None
    return figures(gross, rate, lookups.company_borne(document_type, document_name))


def waiting_payment_forecasts(work_order: str) -> dict:
    """`{payment name: forecast}` for each of a Work Order's payments waiting for approval
    (`WAITING_STATUSES`), on its stored amount and its own vendor, as its approval will tax it. A GST
    payment, a payment already carrying a deduction, or one whose approval would withhold nothing, is
    absent. Two queries plus one rate per vendor. No permission check: the endpoint checks read on the
    Work Order."""
    rows = frappe.db.sql(
        f"""
        SELECT p.name, p.vendor, p.amount
        FROM "tab{payment_tds.PAYMENT_DOCTYPE}" p
        WHERE p.document_type = %(doctype)s AND p.document_name = %(name)s
          AND p.status IN %(statuses)s
          AND COALESCE(p.is_gst_payment, 0) = 0
          AND NOT EXISTS (SELECT 1 FROM "tab{payment_tds.TDS_DOCTYPE}" d WHERE d.project_payment = p.name)
        """,
        {"doctype": payment_tds.SERVICE_REQUEST_DOCTYPE, "name": work_order, "statuses": WAITING_STATUSES},
        as_dict=True,
    )
    if not rows:
        return {}

    company_borne = payment_tds.is_company_borne(payment_tds.SERVICE_REQUEST_DOCTYPE, work_order)
    rates = {vendor: payment_tds.vendor_rate(vendor) for vendor in {row.vendor for row in rows}}
    cheques = _cheque_amounts([row.name for row in rows])
    forecasts = {}
    for row in rows:
        rate = rates[row.vendor]
        if row.name in cheques:
            answer = cheque_figures(row.amount, cheques[row.name], rate)
        else:
            answer = figures(row.amount, rate, company_borne) if rate is not None else None
        if answer:
            forecasts[row.name] = answer
    return forecasts


def payment_forecasts(rows, amounts=None) -> dict:
    """`{payment name: forecast}` for each payment in `rows` (`name, document_type, document_name,
    vendor, amount, is_gst_payment`) whose approval would withhold tax: the approve dialogs' forecast
    (spec #1528 story 59). Taxed on `amounts[name]` when given (a partial approval's figure), else on the
    stored amount. A GST payment, an order that takes no deductions, a vendor with no rate, and a payment
    already carrying a deduction (its tax is recorded) are absent. One query, plus one rate per vendor
    and one category read per order. No permission check: the endpoint reads `rows` as the user."""
    amounts = amounts or {}
    names = [row.name for row in rows]
    if not names:
        return {}
    taxed = set(frappe.get_all(payment_tds.TDS_DOCTYPE, filters={"project_payment": ("in", names)},
                               pluck="project_payment"))
    cheques = _cheque_amounts(names)
    lookups, forecasts = Lookups(), {}
    for row in rows:
        if row.name in taxed:
            continue
        if row.name in cheques and not cint(row.is_gst_payment):
            # A cheque is never part-approved (`CHEQUE_REFUSES_SPLIT`): its stored amount is the request.
            answer = cheque_figures(row.amount, cheques[row.name], lookups.rate(row.vendor))
            if answer:
                forecasts[row.name] = answer
            continue
        answer = forecast(row.document_type, row.document_name, row.vendor, amounts.get(row.name, row.amount),
                          gst_payment=bool(cint(row.is_gst_payment)), lookups=lookups)
        if answer:
            forecasts[row.name] = answer
    return forecasts
