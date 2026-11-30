# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

"""Tax withheld from a Service Request payment — WHEN, at WHAT RATE, and the parent's running total.

⚠️ "TDS" HERE IS **TAX DEDUCTED AT SOURCE**. This repo ALSO uses "TDS" for **TECHNICAL DATA SHEET**
(`TDS Items`, `TDS Repository`, `Project TDS Item List`, `Project TDS Setting` — work packages,
makes, Verified/Not Verified, consultant logos). Same three letters, unrelated concepts, different
owners. A grep for `tds` lands on both families and they must never be reconciled with each other.
The same warning is already written into `Vendors.tds_deduction_percentage`'s own description.

THE SPINE
---------
A deduction is recorded when a payment is APPROVED FROM AN EARLIER STEP -- it enters `Approved` from
`Requested`, `CEO Pending` or `Rejected`, or it is created already `Approved` -- from its vendor's
rate. Its rate never changes afterwards; its figures move only when the payment's amount is edited
(`restate_deduction_on_amount_change`, at that same rate), and it is deleted when the payment is
rejected or deleted -- never once its tax is in a challan.

⚠️ "APPROVED FROM AN EARLIER STEP", NOT "REACHES `Approved`" (#1288, retiring the ADR-0022 owner
ruling "TDS on Approved") -- `APPROVAL_SOURCE_STATUSES` below holds the reasoning and the measured
cases. Two consequences follow from the snapshot rule and both are load-bearing:

  * The RATE IS SNAPSHOTTED onto the row. `Vendors.tds_deduction_percentage` is editable (1,105 of
    1,106 vendors sit at 2%, one at 3%), and a historical deduction that re-read the vendor would
    silently restate itself the day someone edits it.
  * `Project Payments.amount` IS REWRITTEN TO THE NET FIGURE (owner ruling 2026-09-10). The stored
    amount becomes what actually leaves the bank -- see the block below.

⚠️ THE AMOUNT IS REWRITTEN, AND THE ORDER'S `amount_paid` ADDS THE TAX BACK. ONE CHANGE, NOT TWO.
The owner's worked case: `PAY-00103-283`, Rs 38,550 at 2% -> Rs 771.00 withheld -> the payment
amount becomes **Rs 37,779.00**. The gross figure is not lost -- it is kept on the deduction row as
`gross_amount`, which is what makes the rewrite auditable and reversible.

The withheld Rs 771 is the vendor's money, paid to the tax office on their behalf, so it is settled
against the Work Order just as the bank transfer is (ADR-0034 Amendment A, #1509): the SR's
`amount_paid` is its Paid payments PLUS the `Vendor`-borne tax on them, less its Received refunds
(`amount_paid.amount_paid_of`, reading `borne_tds_by_order`), and its `amount_due` is
`total_amount - amount_paid`. A Rs 38,550 SR paid net-37,779 reads Rs 38,550 paid, nothing due.
Tax the COMPANY paid on top (`borne_by` Company) is in neither figure. Before Amendment A the
`amount_paid` was net and `amount_due` subtracted `total_tds` as well; spec #1508's one-time patch
recounts the stored figures of every Work Order.

⚠️ OLD SR PAYMENTS WERE BACKFILLED THE SAME WAY (`patches/v3_0/backfill_sr_payment_tds_deductions`):
each got its deduction row AND its amount netted in one pass, so its tax is counted once. Any later
backfill must do both -- a deduction row on a payment left gross counts the tax twice in
`amount_paid`. A backfill is not a data copy; it is this same change applied backwards.

⚠️ THE REWRITE HAPPENS AT MOST ONCE, guarded by the deduction row's existence: `record_deduction`
returns early when a row is already there, so a re-saved approved payment can never be reduced
twice, with the UNIQUE constraint on `project_payment` as the hard floor under that. An amount
EDITED after approval re-derives the existing row (`restate_deduction_on_amount_change`) and never
writes a second one.

SCOPE, AND WHAT IS DELIBERATELY NOT HERE
----------------------------------------
TAKING a deduction is `Service Requests` ONLY (owner scope, 2026-09-10; `DEDUCTIBLE_PARENTS`). A
`Procurement Orders` payment is never taxed even though 3,695 Paid PO payments carry a figure in the
legacy `Project Payments.tds` column -- widening to POs is a scope decision, not a refactor, and
`Procurement Orders` has no `total_tds` field to receive the total. The tax RECORDED on 86 old PO
payments (`backfill_po_payment_tds_deductions`) does COUNT, as a Work Order's does, once its payment
is netted (`TAX_COUNTED_PARENTS`, ADR-0034 Amendment B, #1534).

NOT here, and each absence is deliberate:
  * No REVERSAL STATUS, by owner ruling 2026-09-10. An earlier draft carried a `Deducted/Reversed`
    Select; there is no reversal, so a deduction is simply DELETED with the payment it belongs to
    (`controllers/project_payments.on_trash`), or when the payment is rejected
    (`give_back_tax_on_reject`). A status whose second option nothing ever writes is a field that
    only invites the question. ⚠️ NEITHER ONCE ITS TAX IS IN A CHALLAN (#1535): deposited tax can't
    disappear, so such a payment can't be deleted, rejected or have its amount changed
    (`refuse_if_deposited`), and the deduction itself is locked
    (`controllers/payment_tds_deduction`).
  * No NET AMOUNT FIELD, same ruling. Once this module rewrites `Project Payments.amount` to the
    net figure, that column IS the net -- storing a second copy here could only drift from it.
    `gross_amount` is kept because the rewrite destroys the original and nothing else remembers it.
  * No tax on a REJECTED payment (#1535): rejecting one deletes its deduction and puts its amount
    back to the gross (`give_back_tax_on_reject`), so no tax is held for money that didn't go out.
  * No tax on a GST PAYMENT, ever (ADR-0030, `is_gst_payment`): TDS is taken on base value only, so
    a Work Order's GST is paid as its own payment and `is_deductible` refuses it.

TWO KINDS OF ROW, ONE DOCTYPE (#1523, spec #1522)
-------------------------------------------------
A `Payment TDS Deduction` names exactly one source: a `project_payment` (a Work Order or PO payment,
section 194C) or a `non_project_expense` (an Office Rent expense, section 194-I), never both and never
neither (`deduction_link_problem`, run on every save by `controllers/payment_tds_deduction.validate`).
Both links are UNIQUE. ⚠️ EVERY WORK ORDER, PO, VENDOR OR PROJECT READER JOINS THROUGH `project_payment`
(`counted_deductions_sql`, the one source every order, vendor and project figure reads, with
`total_tds_of` and `order_payments.load_payments`), so an expense row, whose `project_payment` is empty,
can never reach an order's total TDS, Amount Paid or Amount Due, a project's outflow, or a request cap. A new reader must do the same, never filter on the
row's snapshot `vendor` / `project` / `document_name`. The challan total (`recompute_challan_reconciled`)
and the TDS register read every row, which is right: both kinds are paid under the same challans.
"""

from typing import NamedTuple

import frappe
from frappe.utils import cint, flt, nowdate

from nirmaan_stack.services import settlement
from nirmaan_stack.services.outflow_import.ledgers import NON_PROJECT_EXPENSE_DOCTYPE

TDS_DOCTYPE = "Payment TDS Deduction"
#: Set by every server path that records a deduction (`write_deduction`, `expense_tds`): tax is recorded only
#: at approval (spec #1528 story 61), so a Desk or REST insert without it is refused
#: (`controllers/payment_tds_deduction.refuse_insert_outside_approval`). Patches insert under `in_patch`.
RECORDED_BY_SERVER = "tds_recorded_by_server"
PAYMENT_DOCTYPE = "Project Payments"
SERVICE_REQUEST_DOCTYPE = "Service Requests"
PROCUREMENT_ORDER_DOCTYPE = "Procurement Orders"
CHALLAN_DOCTYPE = "TDS Challan Attachment"

# Saves that are NOT a human editing the amount, and must therefore never restate a deduction.
# `on_update` cannot tell who moved the number, so every machine path flags itself on the way in and
# is excluded here by name. The edit dialog writes a plain `updateDoc` and carries no flag, which is
# what makes this seam work at all.
#
# ⚠️ `from_outflow_import` -- THE BANK-STATEMENT IMPORT. It writes the bank's ACTUAL figure onto the
# payment (`services/outflow_import/settle.py`), and any difference there is at most the Rs 5 settle
# window: ROUNDING, not a change in the amount the tax was computed from. Restating off it INVENTS
# TAX -- measured 2026-09-15, a Rs 1 bank difference moved a deduction from 875.56 to 875.58, on a
# row whose tax was already withheld and remitted. That function's own contract is explicit: "NO TDS
# IS EVER WRITTEN ... the window must never be widened to reach a deduction."
#
# ⚠️ `split_approval` -- SPLITTING A PAYMENT THAT ALREADY CARRIES TAX (owner ruling 2026-09-15:
# KEEP THE TAX AS WITHHELD). A split trims the original and carries the balance forward, and the
# amount-change listener read that trim as a new tax base -- measured: a half-split took 875.56 to
# 437.78, rewriting tax that was withheld against the original approval and very likely already paid
# to the department under a challan. A split changes what is still OWED to the vendor, never what was
# already SENT to the government. The ordinary first split is unaffected either way: no deduction
# exists at that moment, so each half is taxed on its own amount when it is approved.
#
# ⚠️ `tds_from_cheque` -- A WORK ORDER CHEQUE'S OWN DEDUCTION (`_record_cheque_deduction`, ADR-0035
# Amendment D). A payment born Approved has its tax withheld in `after_insert`, whose first `db_set` loads
# the doc-before-save at the request (₹30,000) before the netting `db_set` (₹29,401); the insert's own
# `on_update` then read that netting as an edit and grossed the net up at the rounded rate (2.0%):
# ₹600.02 instead of the ₹599 the cheque left off. The figures are the cheque's, exact; nothing to restate.
# Set only while the payment has no doc-before-save (born Approved), so no later save carries it.
#
# `from_adjustment` needs no entry: `controllers/project_payments.on_update` returns on that flag
# before it ever reaches the restatement.
TDS_FROM_CHEQUE_FLAG = "tds_from_cheque"
NO_RESTATE_FLAGS = ("from_outflow_import", "split_approval", TDS_FROM_CHEQUE_FLAG)

# ⚠️ BOUND TO `services/settlement`, NOT RE-SPELT. That module owns the payment lifecycle's
# vocabulary, and this one now reads three more of its names below -- a local `"Approved"` beside a
# `settlement.STATUS_*` in the SAME expression would be two sources for one word.
APPROVED = settlement.STATUS_APPROVED
PAID = settlement.STATUS_PAID

#: The statuses a payment may be approved FROM for tax to be withheld at that approval.
#:
#: ⚠️ THIS RETIRES THE OWNER RULING "TDS ON APPROVED" (ADR-0022, #1288). Withholding on ANY save
#: into `Approved` was correct only while `Approved` could be reached in one direction. The lifecycle
#: gained `Reconciliation Pending` after it (#1282), and Bulk Import's Unreconcile writes
#: `Paid -> Approved` -- so an ordinary undo read as a fresh approval and withheld the tax a SECOND
#: time. Measured on the local site through the real endpoints: a payment with no deduction row was
#: netted 50,000 -> 49,000 by an unreconcile, and a part payment's leftover 38,000 -> 37,240 on top
#: of the original's tax, after which the first line could no longer be unreconciled at all
#: ("Leftover taxed").
#:
#: An approval FROM AN EARLIER STEP is the only thing that means "this money has just been
#: sanctioned": `Requested` and `CEO Pending` are the two gates ahead of it, and `Rejected` is the
#: one way back to them (a payment rejected before its first approval is still taxed when it is
#: re-approved). Coming back from `Reconciliation Pending` or `Paid` is an UNDO, never a decision.
#:
#: ⚠️ A SET, NOT "anything except the settled statuses". A new status inserted into the lifecycle
#: later must be considered on its merits rather than silently inheriting the tax.
APPROVAL_SOURCE_STATUSES = frozenset(
	{settlement.STATUS_REQUESTED, settlement.STATUS_CEO_PENDING, settlement.STATUS_REJECTED}
)

#: TWO QUESTIONS, TWO SETS (#1534, ADR-0034 Amendment B). Never answer one with the other.
#:
#: `DEDUCTIBLE_PARENTS` -- the orders that TAKE a deduction: approving a payment on one withholds tax
#: (`is_deductible`), and only these store a `total_tds`. Work Orders only (owner scope 2026-09-10); a PO
#: payment is never taxed. A frozenset rather than an `==` at each call site so widening to `Procurement
#: Orders` is one edit here plus a `total_tds` field on that doctype -- and so `total_tds` can never be
#: summed for a ledger that has nowhere to store it.
DEDUCTIBLE_PARENTS = frozenset({SERVICE_REQUEST_DOCTYPE})
#: `TAX_COUNTED_PARENTS` -- the orders whose RECORDED tax counts: the tax on their Paid payments'
#: deductions is part of their Amount Paid (vendor-borne), the Vendor Ledger and report, the payment
#: summary and request limits, and project outflow (both kinds). Work Orders and POs: a PO's deductions
#: were all recorded by `patches/v3_0/backfill_po_payment_tds_deductions` (86 payments, 2026-09) and none
#: is ever taken again. Every reader of recorded tax keys on this set (`counted_deductions_sql`).
#:
#: ⚠️ EXCEPT A PAYMENT STILL STORED GROSS (`counted_deductions_sql`): a PO payment of that backfill still
#: carrying its legacy `tds` box holds its tax INSIDE its amount, so the tax counts nowhere on top.
#: `patches/v3_0/net_po_payments_with_tds` cuts each one to net and clears the box, which is what makes
#: its tax count; the ones it skips (bank-matched, tax of Rs 5 or less) keep the box and read as before.
TAX_COUNTED_PARENTS = frozenset({SERVICE_REQUEST_DOCTYPE, PROCUREMENT_ORDER_DOCTYPE})
# An order that takes a deduction must also count it, or its withheld tax would vanish from Amount Paid.
assert DEDUCTIBLE_PARENTS <= TAX_COUNTED_PARENTS

#: Work Order service categories whose TDS the COMPANY pays on top (owner ruling 2026-09-17).
#:
#: A Work Order whose categories are ALL in this set keeps its payment at the requested figure:
#: Rs 800 approved -> Rs 16 recorded at 2% -> the payment STAYS Rs 800, and the Rs 16 is paid to the
#: department on top. Every other Work Order is unchanged -- Rs 800 -> Rs 784 + Rs 16.
#:
#: ⚠️ "ALL", NOT "ANY". A Work Order mixing one of these with any other category (Electrical, ...)
#: is taxed the ordinary way. A Work Order with no categories at all is ordinary too.
#:
#: ⚠️ THE RULE DECIDES ONLY WHEN A DEDUCTION IS CREATED. `record_deduction` stores its answer on the
#: row as `borne_by` (#1451; a stored field by owner ruling 2026-10-16, overriding the 2026-09-17
#: "no new field" ruling), and every reader after that reads the row, never the categories: an
#: amount edit, the Amount Due, the mismatch judge, the request cap, the Work Order page. So a Work
#: Order whose categories change later keeps every deduction it already took as it was taken, and the
#: Misc / Transport Work Orders paid before this rule (their tax withheld from the vendor, owner
#: ruling 2026-10-16) stay vendor-borne. Rows from before the field were backfilled once from their
#: payments (`patches/v3_0/backfill_payment_tds_borne_by`).
#:
#: ⚠️ MIRRORED IN THE FRONTEND by `COMPANY_BORNE_CATEGORIES` in
#: `frontend/src/pages/ProjectPayments/tdsForecast.ts`. Change both or neither.
COMPANY_BORNE_CATEGORIES = frozenset({"Miscellaneous Services", "Transportation Services"})

#: `Payment TDS Deduction.borne_by`: who bears the tax of one deduction, set once when it is created.
#: VENDOR -- withheld from the vendor, the payment cut to the net. COMPANY -- paid by the company on
#: top, the payment kept whole. A row with neither (a raw insert) reads as VENDOR, the column default.
BORNE_BY_VENDOR = "Vendor"
BORNE_BY_COMPANY = "Company"

#: `Payment TDS Deduction.tds_section`: the Income Tax section a row's tax falls under, set once when it
#: is created. 194C on a Work Order payment (contractors; every row from before the field, patch
#: `v3_0.backfill_payment_tds_section`), 194-I on an Office Rent expense (rent). The doctype's Select
#: options are these, in this order, pinned by `services/test_tds_record_shape`.
TDS_SECTION_WORK_ORDER = "194C"
TDS_SECTION_RENT = "194-I"
TDS_SECTIONS = (TDS_SECTION_WORK_ORDER, TDS_SECTION_RENT)


class BorneTds(NamedTuple):
	"""Paid tax split by who bore it (`borne_by`). `vendor` was withheld from the vendor and is part of
	its order's Amount Paid (ADR-0034 Amendments A and B); `company` the company paid on top and is not."""

	vendor: float = 0.0
	company: float = 0.0


__all__ = [
	"APPROVAL_SOURCE_STATUSES",
	"COMPANY_BORNE_CATEGORIES",
	"BORNE_BY_VENDOR",
	"BORNE_BY_COMPANY",
	"TDS_SECTION_WORK_ORDER",
	"TDS_SECTION_RENT",
	"TDS_SECTIONS",
	"BorneTds",
	"DEDUCTIBLE_PARENTS",
	"TAX_COUNTED_PARENTS",
	"deduction_link_problem",
	"is_approval_from_an_earlier_step",
	"is_company_borne",
	"categories_are_company_borne",
	"counted_deductions_sql",
	"paid_borne_tds_sql",
	"borne_tds_by_payment",
	"borne_tds_by_order_sql",
	"borne_tds_by_order",
	"borne_kind",
	"work_order_tds_borne",
	"order_deductions",
	"vendor_borne_tds_on",
	"is_deductible",
	"is_gst_payment",
	"existing_deduction",
	"deposited_challan",
	"challan_label",
	"refuse_if_deposited",
	"COMPANY_BEARS_TDS",
	"MARK_AS_DEPOSIT",
	"COMPANY_BEARS_TDS_FLAG",
	"refuse_raise_after_cut",
	"give_back_tax_on_reject",
	"write_deduction",
	"record_deduction",
	"record_deduction_if_eligible",
	"total_tds_of",
	"sync_total_tds",
]


def is_approval_from_an_earlier_step(previous_status, new_status) -> bool:
	"""Did this save APPROVE the payment, rather than merely put it back in `Approved`?

	PURE -- no database, no document. The controller already holds both statuses
	(`get_doc_before_save`), and this is the one place that says what they mean, so a second call
	site cannot express the rule slightly differently.

	⚠️ THE INSERT PATH IS NOT THIS QUESTION. A payment BORN `Approved` (auto-approve below the
	threshold) has no previous status at all and is handled by `after_insert`, which reaches
	`record_deduction_if_eligible` directly. Passing `None` here answers False, which is right for a
	transition and would be wrong for an insert -- so an insert must never be routed through here.

	⚠️ IT ANSWERS "WAS THIS AN APPROVAL", NOT "MAY TAX BE WITHHELD". `is_deductible` is the other
	half and stays the caller's concern: the two are deliberately separate because one is about the
	TRANSITION and the other about the payment's CURRENT state, and only the second is answerable
	on an insert.
	"""
	return (
		(new_status or "").strip() == APPROVED
		and (previous_status or "").strip() in APPROVAL_SOURCE_STATUSES
	)


def deduction_link_problem(project_payment, non_project_expense) -> str | None:
	"""Why a `Payment TDS Deduction` with these two links may not be saved, or None when it may. Pure.

	A row is the tax withheld from exactly ONE thing: a Project Payment (a Work Order's) or a
	Non-Project Expense (an Office Rent's). Neither leaves a tax record nobody can trace; both would put
	one tax on two ledgers, and a Work Order reader (which joins through `project_payment`) would count
	rent tax.
	"""
	payment = (project_payment or "").strip()
	expense = (non_project_expense or "").strip()
	if payment and expense:
		return (
			f"A TDS record links to a Project Payment or a Non-Project Expense, never both: this one "
			f"names Project Payment {payment} and Non-Project Expense {expense}."
		)
	if not payment and not expense:
		return (
			"A TDS record must link to a Project Payment or a Non-Project Expense: the tax was withheld "
			"from one of them, and this record names neither."
		)
	return None


def is_gst_payment(doc) -> bool:
	"""Is this a GST payment -- one that pays a Work Order's GST only, never base value (ADR-0030)?

	`Project Payments.is_gst_payment`, set once at creation. Every payment made before GST payments
	existed reads 0: a base payment.
	"""
	return bool(cint(doc.get("is_gst_payment")))


def is_deductible(doc) -> bool:
	"""Is this payment one this module withholds tax from, in its CURRENT state?

	Four facts, all of them about the payment itself: it is not a GST payment, the parent ledger is
	deductible, the status is `Approved`, and there is a vendor to look a rate up on. The
	TRANSITION is the caller's concern -- `on_update` already knows whether the status just changed,
	and re-deriving that here would need `get_doc_before_save`, which is `None` on an insert.

	⚠️ A GST PAYMENT IS REFUSED HERE AND NOWHERE ELSE (ADR-0030): TDS is only ever taken on base
	value. Every route that withholds -- single approve, a split's approved half, auto-approve at
	insert, bulk approve, the cheque move's retry -- asks this question first, so none can tax one.
	"""
	if is_gst_payment(doc):
		return False
	if (doc.get("document_type") or "").strip() not in DEDUCTIBLE_PARENTS:
		return False
	if (doc.get("status") or "").strip() != APPROVED:
		return False
	return bool((doc.get("vendor") or "").strip())


def is_company_borne(document_type: str | None, document_name: str | None) -> bool:
	"""Would the company pay the TDS of a deduction taken on this Work Order NOW, leaving the payment
	unreduced? The category rule, asked only when a deduction is created (`record_deduction`); a
	deduction already taken says who bore it on its own row (`borne_by`).

	True only for a `Service Requests` parent whose `service_category_list` is non-empty and holds
	nothing outside `COMPANY_BORNE_CATEGORIES` -- see that constant for the rule and its ruling.

	⚠️ THE HEADER LIST, NOT THE ITEM CATEGORIES. `service_category_list` is what the Work Order was
	raised under and is the one list the frontend can read beside a payment; the item table agreed
	with it on 926 of 927 Work Orders (2026-09-17), the odd one out being a `Penalty` line.
	"""
	if (document_type or "").strip() not in DEDUCTIBLE_PARENTS or not document_name:
		return False

	return categories_are_company_borne(
		frappe.db.get_value(SERVICE_REQUEST_DOCTYPE, document_name, "service_category_list")
	)


def categories_are_company_borne(raw) -> bool:
	"""`is_company_borne` on a Work Order's `service_category_list` as read: for a reader that loads
	many Work Orders in one query (the `borne_by` backfill patch). Pure."""
	# A Postgres `json` column can arrive already decoded or as text, depending on the driver path.
	try:
		parsed = frappe.parse_json(raw) if isinstance(raw, str) else raw
	except Exception:
		return False
	if not isinstance(parsed, dict):
		return False

	categories = {
		(entry.get("name") or "").strip()
		for entry in (parsed.get("list") or [])
		if isinstance(entry, dict)
	}
	categories.discard("")
	return bool(categories) and categories <= COMPANY_BORNE_CATEGORIES


def _sql_names(doctypes) -> str:
	"""A SQL list of doctype names for an `IN (...)`. Only ever given this module's own constants."""
	return ", ".join(f"'{name}'" for name in sorted(doctypes))


def vendor_borne_sql(alias: str) -> str:
	"""SQL: the deduction row `alias` was withheld from the payee (Vendor), a blank `borne_by` reading as the
	column default, Vendor. The one spelling of that test for every query (`counted_deductions_sql`,
	`withheld_expense_bill_sql`)."""
	return f"COALESCE(NULLIF({alias}.borne_by, ''), '{BORNE_BY_VENDOR}') <> '{BORNE_BY_COMPANY}'"


def withheld_expense_bill_sql() -> str:
	"""A derived table: one row per Non-Project Expense whose tax was withheld from its payee (Office Rent,
	spec #1522), with `non_project_expense` and its full bill, `bill_amount`: the base rent the record keeps
	as its gross plus the GST the Expense keeps (spec #1613; 0 on a rent split before GST existed). The
	expense is stored at what the landlord gets, so this is the approval queue's "Req. Amount". Its frontend
	twin is `utils/expenses/expenseTds.withheldBill` (the expense screens and the TDS register's Paid Amount)."""
	return f"""
		SELECT d.non_project_expense, d.gross_amount + COALESCE(e.gst_amount, 0) AS bill_amount
		FROM "tab{TDS_DOCTYPE}" d
		JOIN "tab{NON_PROJECT_EXPENSE_DOCTYPE}" e ON e.name = d.non_project_expense
		WHERE d.non_project_expense IS NOT NULL AND {vendor_borne_sql("d")}
	"""


def requested_amount_sql(alias: str) -> str:
	"""SQL: the full bill ("Req. Amount") of a payment, from a `counted_deductions_sql` row `alias`. A
	payment that was cut by its tax (stored amount + tax = gross, to the rupee) reads its deduction's gross,
	whoever bears the tax now: a cut payment the retired *TDS paid by company* marked (#1537) kept every figure
	(story 46) and is still that bill (walk W5). Otherwise its stored amount plus any tax withheld from it (a kept-whole
	payment, or one a part settlement trimmed below its gross)."""
	return (
		f"CASE WHEN ABS({alias}.payment_amount + {alias}.tds_amount - {alias}.gross_amount) < 1 "
		f"THEN {alias}.gross_amount ELSE {alias}.payment_amount + {alias}.vendor_borne_tds END"
	)


def counted_deductions_sql() -> str:
	"""A derived table: one row per payment whose deduction COUNTS (`project_payment` is unique),
	WHATEVER THE PAYMENT'S STATUS, with the payment's own `project_payment` (its name), `status`,
	`vendor`, `project`, `document_type`, `document_name`, `payment_date` and `creation`, the
	deduction's `tds_amount` and `borne_by` (blank reads `Vendor`, the column default), and its tax
	split by who bore it: `vendor_borne_tds` was withheld from the vendor and is part of its order's
	Amount Paid (ADR-0034 Amendments A and B); `company_borne_tds` the company paid on top and is not.

	THE ONE SOURCE of recorded tax. A deduction counts when its payment's order is in
	`TAX_COUNTED_PARENTS` and the payment is not STILL STORED GROSS: an order that takes no deductions
	(a PO) whose payment still carries the legacy `Project Payments.tds` box holds the tax inside its
	amount (`patches/v3_0/backfill_po_payment_tds_deductions` wrote the record beside a gross payment),
	so counting it on top would count it twice. `patches/v3_0/net_po_payments_with_tds` cuts such a
	payment to net and clears the box. A Work Order payment is always cut when its deduction is written
	(`write_deduction`; the SR backfill netted and left the box filled), so the box means nothing there.

	Read through `paid_borne_tds_sql` (its Paid payments) by the Amount Paid writer and the mismatch
	judge (`borne_tds_by_order_sql`), the Vendor Ledger (`borne_tds_by_payment`), the Vendor report
	(`services/vendor_paid`) and project outflow (`services/project_money`); whole by the payment
	summary (`services/order_payments`), the request limits (`services/finance`) and the payments
	pop-up (`order_deductions`); through `paid_borne_tds_sql` per payment by the Audit View report
	(`api/reports/audit_view`, Vendor- and Company-borne both). Read off each row's stored `borne_by` (#1451), never off the
	categories or the amounts: a part settlement cuts a kept-whole payment below its gross, an amount
	edit moves both figures, and a Work Order's categories can change after the fact.
	"""
	return f"""
		SELECT p.name AS project_payment, p.status, p.vendor, p.project, p.document_type,
		       p.document_name, p.payment_date, p.creation, p.amount AS payment_amount, d.gross_amount,
		       d.tds_amount,
		       COALESCE(NULLIF(d.borne_by, ''), '{BORNE_BY_VENDOR}') AS borne_by,
		       CASE WHEN {vendor_borne_sql("d")} THEN d.tds_amount ELSE 0 END AS vendor_borne_tds,
		       CASE WHEN {vendor_borne_sql("d")} THEN 0 ELSE d.tds_amount END AS company_borne_tds
		FROM "tab{TDS_DOCTYPE}" d
		INNER JOIN "tab{PAYMENT_DOCTYPE}" p ON p.name = d.project_payment
		WHERE p.document_type IN ({_sql_names(TAX_COUNTED_PARENTS)})
		  AND NOT (p.document_type NOT IN ({_sql_names(DEDUCTIBLE_PARENTS)})
		           AND COALESCE(TRIM(p.tds), '') <> '')
	"""


def paid_borne_tds_sql() -> str:
	"""`counted_deductions_sql` for PAID payments only. Only a Paid payment's tax is paid money: in its
	order's Amount Paid and `total_tds`, the vendor's paid figures and project outflow. Keyed by the
	PAYMENT's order, project and date, never the deduction's: a Paid payment moved to another order
	takes its tax along.
	"""
	return f"""
		SELECT c.* FROM ({counted_deductions_sql()}) c
		WHERE c.status = '{PAID}'
	"""


def _borne_tds(row) -> BorneTds:
	return BorneTds(flt(row.vendor_borne_tds, 2), flt(row.company_borne_tds, 2))


def borne_tds_by_payment(vendor: str) -> dict[str, BorneTds]:
	"""`{payment name: BorneTds}` for every Paid payment of `vendor` that carries a deduction
	(`paid_borne_tds_sql`); a payment with none is absent. One query, keyed by the payment's own
	`vendor` as the Vendor Ledger is.
	"""
	if not vendor:
		return {}
	rows = frappe.db.sql(
		f"""
		SELECT t.project_payment, t.vendor_borne_tds, t.company_borne_tds
		FROM ({paid_borne_tds_sql()}) t
		WHERE t.vendor = %(vendor)s
		""",
		{"vendor": vendor},
		as_dict=True,
	)
	return {row.project_payment: _borne_tds(row) for row in rows}


def borne_tds_by_order_sql(exclude_payment: bool = False) -> str:
	"""A derived table `(document_name, vendor_borne_tds, company_borne_tds)`: per order of
	`%(doctype)s`, the tax on its Paid payments' deductions, split by who bore it
	(`paid_borne_tds_sql`). Together the two are a Work Order's `total_tds` (a PO stores none). With
	`exclude_payment`, the payment `%(exclude)s` is left out.

	THE ONE SOURCE of "tax by order": the Amount Paid writer (`amount_paid.amount_paid_of`, through
	`borne_tds_by_order`) selects from it and the mismatch judge (`services/amount_paid_drift.mismatches`)
	joins it into its one query, so the two cannot disagree.
	"""
	return f"""
		SELECT t.document_name,
		       SUM(t.vendor_borne_tds) AS vendor_borne_tds,
		       SUM(t.company_borne_tds) AS company_borne_tds
		FROM ({paid_borne_tds_sql()}) t
		WHERE t.document_type = %(doctype)s
		  {"AND t.project_payment <> %(exclude)s" if exclude_payment else ""}
		GROUP BY t.document_name
	"""


def borne_tds_by_order(document_type: str, names, exclude_payment: str | None = None) -> dict[str, BorneTds]:
	"""`{name: BorneTds}` for the given POs or Work Orders (`borne_tds_by_order_sql`); an order with no
	paid tax is absent. Empty for an order type whose recorded tax does not count (`TAX_COUNTED_PARENTS`).

	`exclude_payment` as in `total_tds_of`: a payment being trashed is still in the table, and its tax
	must leave these figures as it leaves `total_tds`.
	"""
	names = sorted({n for n in names or () if n})
	if document_type not in TAX_COUNTED_PARENTS or not names:
		return {}
	rows = frappe.db.sql(
		f"""
		SELECT t.document_name, t.vendor_borne_tds, t.company_borne_tds
		FROM ({borne_tds_by_order_sql(bool(exclude_payment))}) t
		WHERE t.document_name IN %(names)s
		""",
		{"doctype": document_type, "names": tuple(names), "exclude": exclude_payment},
		as_dict=True,
	)
	return {row.document_name: _borne_tds(row) for row in rows}


#: Who bore a Work Order's paid TDS, as its page labels it (`borne_kind`).
BORNE_KIND_WITHHELD = "withheld"
BORNE_KIND_COMPANY = "company"
BORNE_KIND_PART = "part"


def borne_kind(withheld, company) -> str | None:
	"""`withheld` / `company` / `part` for a Work Order's paid TDS split; None when it has none. Pure."""
	withheld, company = flt(withheld, 2), flt(company, 2)
	if withheld > 0 and company > 0:
		return BORNE_KIND_PART
	if company > 0:
		return BORNE_KIND_COMPANY
	if withheld > 0:
		return BORNE_KIND_WITHHELD
	return None


def work_order_tds_borne(work_order: str) -> dict:
	"""`{withheld, company, kind}` for one Work Order: the tax on its PAID payments' deductions, split
	by `borne_by`, and the kind (`borne_kind`). Feeds the Work Order page's Amount Paid hover
	(`api/payments/work_order_tds`): `withheld` is the part of the WO's `amount_paid` that went to the
	tax office for the vendor, `company` the tax paid on top, outside it.

	THE WRITER'S OWN SOURCE, `borne_tds_by_order`, so the hover cannot disagree with the stored
	Amount Paid it splits.

	⚠️ `Paid` ONLY, LIKE `amount_paid` AND `total_tds`. With none paid yet, `kind` reads the deductions
	recorded on its other payments (#1537): a record says who bore the tax, whatever the Work Order's
	categories are now (*TDS paid by company* may have marked it). Only with no deduction at all does the
	category rule (`is_company_borne`) say who would bear the next one. No permission check: the
	endpoint checks read on the Work Order.
	"""
	withheld, company = borne_tds_by_order(SERVICE_REQUEST_DOCTYPE, [work_order]).get(work_order, BorneTds())
	kind = borne_kind(withheld, company)
	if kind is None:
		recorded = order_deductions(SERVICE_REQUEST_DOCTYPE, work_order).values()
		kind = borne_kind(
			sum(d["tds_amount"] for d in recorded if d["borne_by"] != BORNE_BY_COMPANY),
			sum(d["tds_amount"] for d in recorded if d["borne_by"] == BORNE_BY_COMPANY),
		)
	if kind is None:
		kind = (
			BORNE_KIND_COMPANY
			if is_company_borne(SERVICE_REQUEST_DOCTYPE, work_order)
			else BORNE_KIND_WITHHELD
		)
	return {"withheld": withheld, "company": company, "kind": kind}


def order_deductions(document_type: str, document_name: str) -> dict:
	"""`{payment name: {tds_amount, borne_by, requested_amount}}`: the counted deduction on each of one PO's or Work
	Order's payments (`counted_deductions_sql`), WHATEVER THE PAYMENT'S STATUS, for the Work Order
	page's transactions table (one row per payment, Approved ones included) and the payments pop-up. A
	payment with none -- or still stored gross -- is absent. One query.

	No permission check: the endpoints check read on the order.
	"""
	rows = frappe.db.sql(
		f"""
		SELECT c.project_payment, c.tds_amount, c.borne_by, {requested_amount_sql("c")} AS requested_amount
		FROM ({counted_deductions_sql()}) c
		WHERE c.document_type = %(doctype)s AND c.document_name = %(name)s
		""",
		{"doctype": document_type, "name": document_name},
		as_dict=True,
	)
	return {
		row.project_payment: {"tds_amount": flt(row.tds_amount, 2), "borne_by": row.borne_by,
							  "requested_amount": flt(row.requested_amount, 2)}
		for row in rows
	}


def paid_payment_deductions(document_type: str) -> dict[str, dict]:
	"""`{payment name: {tds_amount, borne_by, document_name}}`: the counted deduction on every PAID payment
	of one order type (`paid_borne_tds_sql`), for Reports > WO > Payment Voucher Uploads (#1543), which
	lists Paid Work Order payments. One query.

	No permission check: the endpoint keeps only the orders the caller may read.
	"""
	rows = frappe.db.sql(
		f"""
		SELECT c.project_payment, c.tds_amount, c.borne_by, c.document_name
		FROM ({paid_borne_tds_sql()}) c
		WHERE c.document_type = %(doctype)s
		""",
		{"doctype": document_type},
		as_dict=True,
	)
	return {
		row.project_payment: {
			"tds_amount": flt(row.tds_amount, 2),
			"borne_by": row.borne_by,
			"document_name": row.document_name,
		}
		for row in rows
	}


def vendor_borne_tds_on(document_type: str, document_name: str, statuses) -> float:
	"""The tax withheld from the vendor (`borne_by` Vendor) on one order's payments at `statuses`
	(`counted_deductions_sql`): what its payments' stored amounts lack of what was requested. The PO
	request limit counts each payment gross with it (`services/finance`). 0 for an order type whose
	recorded tax does not count."""
	if document_type not in TAX_COUNTED_PARENTS or not document_name or not statuses:
		return 0.0
	total = frappe.db.sql(
		f"""
		SELECT COALESCE(SUM(c.vendor_borne_tds), 0)
		FROM ({counted_deductions_sql()}) c
		WHERE c.document_type = %(doctype)s AND c.document_name = %(name)s AND c.status IN %(statuses)s
		""",
		{"doctype": document_type, "name": document_name, "statuses": tuple(statuses)},
	)[0][0]
	return flt(total, 2)


def existing_deduction(payment_name: str) -> str | None:
	"""The deduction already recorded against this payment, if any.

	⚠️ A CHECK, NOT THE GUARANTEE. `Payment TDS Deduction.project_payment` is UNIQUE, and that
	constraint is what actually makes a second row impossible; this read exists so the ordinary
	path returns quietly instead of raising a duplicate-key error at every re-save of an approved
	payment. Removing the unique index and keeping this would be a check-then-act race.
	"""
	if not payment_name:
		# A blank filter would match an expense row, whose `project_payment` is empty.
		return None
	return frappe.db.get_value(TDS_DOCTYPE, {"project_payment": payment_name}, "name")


def vendor_rate(vendor: str):
	"""The vendor's TDS rate, or `None` when there is nothing to deduct.

	A blank, zero or negative rate answers `None` rather than 0 so the caller writes NO ROW at all.
	A zero-value deduction row would be a claim that tax was withheld, which is a different
	statement from "this vendor is not deducted from" -- and it would sit in the audit trail as one.
	"""
	if not vendor:
		return None
	rate = flt(frappe.db.get_value("Vendors", vendor, "tds_deduction_percentage"))
	return rate if rate > 0 else None


def deposited_challan(payment_name: str | None) -> str | None:
	"""The TDS challan this payment's deduction is in, or None: its tax has gone to the government."""
	if not payment_name:
		return None
	return frappe.db.get_value(
		TDS_DOCTYPE, {"project_payment": payment_name, "tds_challan": ["is", "set"]}, "tds_challan"
	)


def challan_label(challan: str) -> str:
	"""`TDC-26-00001 (challan no. 00069)`: the record name and the number printed on the receipt."""
	number = frappe.db.get_value(CHALLAN_DOCTYPE, challan, "challan_no")
	return f"{challan} (challan no. {number})" if number else challan


def refuse_if_deposited(payment_name: str | None, refused: str) -> None:
	"""Refuse a change to a payment whose tax is in a challan (#1535). `refused` completes the message
	after the payment's name: "can't be deleted", "can't have its amount changed".

	Deposited tax can't disappear from the books: deleting the payment would delete its deduction,
	rejecting it gives the tax back, and an amount edit restates it -- each would leave the challan
	claiming tax that no longer exists, and free that balance to be spent twice.
	"""
	challan = deposited_challan(payment_name)
	if challan:
		frappe.throw(
			f"{payment_name} {refused}: its TDS is already deposited under TDS challan "
			f"{challan_label(challan)}.",
			title="TDS already deposited",
		)


#: The two Admin actions that put a cut payment back to its full request before it is paid
#: (`services/tds_cut_undo`, owner 2026-10-27). The raise refusal names them, so the three read the same.
COMPANY_BEARS_TDS = "Company Bears TDS"
MARK_AS_DEPOSIT = "Mark as Deposit"
#: Set on the deduction by *Company Bears TDS*: the one save allowed to move `borne_by`
#: (`controllers/payment_tds_deduction.refuse_hand_written_borne_by`).
COMPANY_BEARS_TDS_FLAG = "company_bears_tds"


def refuse_raise_after_cut(doc, before) -> None:
	"""A payment whose tax was cut from it (`borne_by` Vendor) can't be raised (#1537, story 45).

	Once cut, the stored amount is the net, so a raised figure is read as a new net and the tax is
	grossed up on it again (`restate_deduction_on_amount_change`): Rs 9,800 raised back to Rs 10,000
	reads as 10,204 gross, 204 withheld, and the vendor looks overpaid by the tax. To pay the vendor the
	full request before the payment is paid, an Admin uses *Company Bears TDS* or *Mark as Deposit*
	(`services/tds_cut_undo`), which restore the gross without a restate. Lowering stays allowed and
	restates the tax. A payment kept whole (`borne_by` Company) was never cut, so its raise is a new full
	bill and is taxed on top as before.

	The caller skips the saves that move the amount without a person editing it (the restate's flags).
	"""
	if not before or flt(doc.get("amount"), 2) <= flt(before.get("amount"), 2) or is_gst_payment(doc):
		return
	row = frappe.db.get_value(TDS_DOCTYPE, {"project_payment": doc.name}, ["tds_amount", "borne_by"], as_dict=True)
	if not row or row.borne_by == BORNE_BY_COMPANY:
		return
	frappe.throw(
		f"{doc.name} can't be raised from ₹{flt(before.amount, 2):,.2f} to ₹{flt(doc.amount, 2):,.2f}: its TDS "
		f"of ₹{flt(row.tds_amount, 2):,.2f} was already cut from it, and a higher amount would be read as a "
		f"new net with the tax added again. To pay the vendor the full request, an Admin uses "
		f"\"{COMPANY_BEARS_TDS}\" or \"{MARK_AS_DEPOSIT}\" on this payment before it is paid.",
		title="TDS already cut",
	)


def give_back_tax_on_reject(doc) -> str | None:
	"""A rejected payment holds no tax (#1535): delete its deduction and put its amount back to the full
	bill (`gross_amount`). Returns the deduction removed, or None when it carried none.

	Only for tax not yet in a challan: the payment's `validate` refuses the reject otherwise
	(`refuse_if_deposited`), so this never takes deposited tax. `db_set`, as `write_deduction`'s cut:
	it runs inside the payment's own save. Commits nothing (bulk reject saves in savepoints) and recounts
	nothing: a Rejected payment's tax counts nowhere. Approving it again takes the tax afresh from the
	gross (`APPROVAL_SOURCE_STATUSES` holds `Rejected`).
	"""
	row = frappe.db.get_value(TDS_DOCTYPE, {"project_payment": doc.name}, ["name", "gross_amount"], as_dict=True)
	if not row:
		return None
	frappe.db.delete(TDS_DOCTYPE, {"name": row.name})
	gross = flt(row.gross_amount, 2)
	doc.db_set({"amount": gross if gross > 0 else doc.amount, "payment_tds": None})
	return row.name


def tds_on(gross, rate) -> float:
	"""The tax a new deduction takes on `gross` at `rate` %, rounded as it is stored. Pure. The one
	formula approval (`record_deduction`) and the request preview (`services/tds_forecast`) share."""
	return flt(flt(gross) * flt(rate) / 100.0, 2)


def is_withholdable(gross, tds_amount) -> bool:
	"""Would a deduction of `tds_amount` on `gross` be written at all (`write_deduction`)? Pure.

	A refund or zero-value payment has nothing to withhold from; a deduction that swallows the whole
	payment is bad data rather than a deduction, and netting it would produce a zero or negative amount
	that every downstream sum would then carry."""
	gross, tds_amount = flt(gross), flt(tds_amount, 2)
	return gross > 0 and 0 < tds_amount < gross


def recompute_challan_reconciled(challan: str | None) -> float | None:
	"""A challan's `reconciled_amount` IS the sum of the deductions pointing at it. Re-derive it.

	Called by Pay TDS (`api/tds_challan/pay_tds`) after it links deductions. Since #1535 nothing else
	moves the sum: a deduction in a challan can't be deleted, rejected, restated or edited
	(`refuse_if_deposited`, `controllers/payment_tds_deduction`). Before that, deleting a payment took
	its deposited deduction with it by raw SQL, and a challan read Rs 150 used with zero deductions
	behind it.

	⚠️ ALWAYS RECOMPUTED FROM SOURCE, NEVER ADJUSTED BY A DELTA (the repo's standing rule for a
	derived field): any caller, in any order, lands on the same number.

	It does not raise; the over-application guard belongs to the PAY path, which checks capacity
	before it writes. It lives in this service so that a future unlink path in a controller can reuse
	it rather than subtract.

	Returns the recomputed total, or None when there is nothing to recompute.
	"""
	if not challan:
		return None
	if not frappe.db.exists(CHALLAN_DOCTYPE, challan):
		return None

	total = frappe.db.sql(
		f"""
		SELECT COALESCE(SUM(tds_amount), 0)
		FROM "tab{TDS_DOCTYPE}"
		WHERE tds_challan = %s
		""",
		(challan,),
	)[0][0]
	total = flt(total, 2)

	# `update_modified=False`: re-deriving a total is not an edit a person made, and stamping it
	# would push the challan to the top of every list sorted by `modified`.
	frappe.db.set_value(CHALLAN_DOCTYPE, challan, "reconciled_amount", total, update_modified=False)
	return total


def restate_deduction_on_amount_change(doc) -> str | None:
	"""Re-derive an existing deduction after its payment's amount was edited.

	⚠️ THE EDITED FIGURE IS THE NET, NOT THE GROSS. Once a deduction exists, `Project Payments.amount`
	IS what leaves the bank -- the gross survives ONLY on the deduction row -- so an edit to it is an
	edit to the net, and the other two figures are re-derived from it:

	    gross = net / (1 - rate/100)          tds = gross - net

	⚠️ EXCEPT FOR A DEDUCTION THE COMPANY BORE (`borne_by` = Company), whose payment was never
	reduced: there the edited figure IS the gross, and `tds = amount * rate/100`. Read off the row,
	never the Work Order's categories, which may have changed since (#1451); `borne_by` itself is
	never restated.

	⚠️ ON A `Vendor` ROW ONLY A LOWERING GETS HERE (#1537): a raise is refused in the payment's
	`validate` (`refuse_raise_after_cut`), because a raised net grossed the tax up again.

	⚠️ AT THE DEDUCTION'S OWN SNAPSHOTTED RATE, NEVER THE VENDOR'S CURRENT ONE. 561 of 629 rows
	already carry a rate that differs from their vendor's today, so re-reading the master would
	restate a historical deduction at a rate that was never withheld from anyone.

	⚠️ IT MUST NOT RE-NET THE PAYMENT. `write_deduction` rewrites `amount` ONCE, at creation.
	Subtracting the tax again here would shrink the payment on every edit -- silently, and
	compounding with each save.

	⚠️ NEVER REACHED FOR DEPOSITED TAX (#1535). The payment's `validate` refuses any amount edit
	(`refuse_amount_change_if_deposited`) while its deduction is in a challan, on the same flags this is
	skipped on, so a restate never moves a challan's figures.

	⚠️ A GST PAYMENT IS NEVER RESTATED. It never carries a deduction through the app
	(`is_deductible`); if one was planted by hand, an edit must not re-derive a tax that should not
	exist.

	Returns the deduction's name when it was looked at, or None when the payment carries none.
	"""
	if is_gst_payment(doc):
		return None
	name = existing_deduction(doc.name)
	if not name:
		return None

	row = frappe.db.get_value(
		TDS_DOCTYPE,
		name,
		["gross_amount", "tds_amount", "tds_percentage", "borne_by"],
		as_dict=True,
	)
	rate = flt(row.get("tds_percentage"))
	amount = flt(doc.get("amount"))

	# A rate of 0 or >= 100 cannot be inverted (the divisor would be zero or negative) and a
	# non-positive amount has no tax to carry. Leave the row exactly as it was withheld.
	if rate <= 0 or rate >= 100 or amount <= 0:
		return name

	if row.get("borne_by") == BORNE_BY_COMPANY:
		# The payment was never reduced, so the edited figure IS the gross and the tax is taken on
		# it directly -- the same arithmetic `record_deduction` used at approval.
		gross = amount
		tds = flt(gross * rate / 100.0, 2)
	else:
		gross = flt(amount / (1 - rate / 100.0), 2)
		tds = flt(gross - amount, 2)
	if gross == flt(row.get("gross_amount"), 2) and tds == flt(row.get("tds_amount"), 2):
		return name

	frappe.db.set_value(TDS_DOCTYPE, name, {"gross_amount": gross, "tds_amount": tds})

	# The parent's Amount Paid, `total_tds` and Amount Due: the payment save recounted them BEFORE
	# this restate ran, and a vendor-borne tax is part of the Amount Paid (#1509).
	_recount_parent(doc)
	return name


def _recount_parent(doc) -> None:
	"""Recount the order of payment `doc` through the one writer after its deduction changed, when the
	payment is Paid: only a Paid payment's tax counts in the order's Amount Paid, `total_tds` and Amount
	Due, so any other status moves nothing (and stamps no `modified` on the order). Commits nothing.

	⚠️ `write_amount_paid` IS A `set_value`, SO NO HOOK FIRES, AND THE TAX ON A PAID PAYMENT MOVES ITS
	PROJECT'S OUTFLOW (#1510). The CEO Hold re-check is left to the payment's own hooks, and runs AFTER
	this on both callers' paths:
	  * restate (`restate_deduction_on_amount_change`): reached from `controllers/project_payments.on_update`
	    on an amount edit of a Paid payment. `hooks.py` runs `project_cashflow_hold_update.on_project_payment`
	    after that `on_update`, and an amount edit changes the payment's `paid_money`, so it re-checks the
	    project on the restated figures (`test_amount_paid_tds`, the restate test).
	  * record (`write_deduction`): every approval route records at `Approved`, where this returns, so the
	    project's outflow is unchanged until the payment reaches Paid, whose save re-checks it. Only the
	    historical backfill patches write a deduction on a Paid payment, and CEO Hold is skipped in a patch.
	A deduction deleted on its own re-checks in `controllers/payment_tds_deduction.after_delete`."""
	if (doc.get("status") or "").strip() != PAID:
		return
	# Local: `amount_paid` imports this module.
	from nirmaan_stack.services.amount_paid import write_amount_paid

	write_amount_paid(doc.get("document_type"), doc.get("document_name"))


def write_deduction(
	doc,
	*,
	tds_amount,
	tds_percentage,
	payment_approved_on: str | None = None,
	update_modified: bool = True,
	borne_by: str = BORNE_BY_VENDOR,
) -> str | None:
	"""Record ONE deduction and net the payment. The caller supplies the FIGURES; this owns the
	record, the ordering and the guards.

	`borne_by` is stored on the row and decides the payment: VENDOR (the default) cuts it to the net,
	COMPANY leaves it at the gross -- the company pays the tax on top (`is_company_borne`, asked by
	`record_deduction`). The default keeps the historical backfills, which call this directly, writing
	exactly what they always wrote.

	⚠️ IT EXISTS BECAUSE THE TWO ERAS SOURCE THE TAX DIFFERENTLY BUT MUST WRITE IT IDENTICALLY.
	A payment approved from now on derives its tax from the vendor's CURRENT rate
	(`record_deduction`); a historical payment carries the figure that was ACTUALLY withheld in
	`Project Payments.tds`, and 537 of 625 of those were taken at 1% while the vendor master now
	says 2% — so recomputing history from the vendor would restate 1,262 real deductions. Two write
	paths would be two chances to get the ordering, the netting or the idempotency subtly different;
	one function with two callers cannot.

	Returns the deduction's name, or `None` when there was nothing to record.
	"""
	existing = existing_deduction(doc.name)
	if existing:
		# SELF-HEAL THE MIRROR. `Payment TDS Deduction` is the authority; the payment's
		# `payment_tds` is a convenience copy, so a blank one -- a row written before the field
		# existed, or a write that died between the insert and the mirror -- is repaired by any
		# later save rather than staying wrong forever. This is what keeps the second copy from
		# drifting. `update_modified=False`: repairing a mirror is not an edit anyone made.
		if not doc.get("payment_tds"):
			doc.db_set("payment_tds", existing, update_modified=False)
		return existing

	gross = flt(doc.get("amount"))
	tds_amount = flt(tds_amount, 2)

	if not is_withholdable(gross, tds_amount):
		return None

	net = flt(gross - tds_amount, 2)

	row = frappe.new_doc(TDS_DOCTYPE)
	row.update(
		{
			"project_payment": doc.name,
			"document_type": doc.get("document_type"),
			"document_name": doc.get("document_name"),
			"vendor": doc.get("vendor"),
			"project": doc.get("project"),
			"gross_amount": gross,
			"tds_percentage": flt(tds_percentage, 2),
			"tds_amount": tds_amount,
			"payment_approved_on": payment_approved_on or nowdate(),
			# A deduction written on a payment that is already Paid (#1509) carries its date at once;
			# every later move in or out of Paid is `sync_payment_date`'s.
			"payment_date": doc.get("payment_date") if doc.get("status") == PAID else None,
			"borne_by": borne_by,
			"tds_section": TDS_SECTION_WORK_ORDER,
		}
	)
	row.flags[RECORDED_BY_SERVER] = True
	row.insert(ignore_permissions=True)

	# Mirror the deduction onto the payment (owner request 2026-09-15), so the link can be read
	# from the payment side without a reverse lookup.
	#
	# ⚠️ THE DEDUCTION ROW REMAINS THE AUTHORITY. `project_payment` is UNIQUE and that constraint
	# is what makes this whole flow idempotent; this column is a copy, and a copy can disagree --
	# which is why it is READ-ONLY on the form, written only here, and repaired by the early-return
	# branch above whenever it is found blank.
	#
	# `db_set`, not assignment, for the same reason as `amount` below: on the hook path this runs
	# inside the payment's own save, so a plain assignment would be discarded.
	doc.db_set("payment_tds", row.name, update_modified=update_modified)

	# A company-borne Work Order keeps its payment at the gross figure: the vendor receives it in
	# full and the tax is paid on top (owner ruling 2026-09-17, `COMPANY_BORNE_CATEGORIES`).
	if borne_by != BORNE_BY_COMPANY:
		# The payment now states what will actually leave the bank (owner ruling 2026-09-10).
		#
		# ⚠️ THE DEDUCTION ROW IS WRITTEN FIRST, AND THE ORDER IS THE SAFETY. `gross_amount` is the only
		# surviving record of the original figure, so if the insert fails the amount must still be
		# untouched -- a reduced payment with no row saying why, and no way to recover the gross, is the
		# one unrecoverable state this function can produce. Same reasoning as the outflow import's
		# `record_settlement`, which inserts its match before flipping the row it describes.
		#
		# ⚠️ `db_set`, NOT `doc.amount = ...`. On the hook path this runs INSIDE the payment's own save,
		# so assigning to the field would be discarded -- the row is already written by the time a hook
		# sees it. `db_set` updates the column and the in-memory doc together, and fires no further
		# lifecycle events, so it cannot recurse back into this function.
		doc.db_set("amount", net, update_modified=update_modified)

	# Every approval route takes the tax at `Approved`, where it counts nowhere yet; a deduction written
	# on a payment already Paid moves its order's Amount Paid at once (#1509).
	_recount_parent(doc)
	return row.name


def sync_payment_date(doc) -> None:
	"""Copy a Project Payment's `payment_date` onto its deduction while it is Paid, and clear it when it
	leaves Paid (Unreconcile, Revert to Approved). Called from the payment's `on_update`; an Office Rent
	expense's twin is `expense_tds.sync_expense_payment_date`.

	Rows already Paid when the field was added (owner 2026-10-29) were filled once by the patch
	`v3_0.backfill_payment_tds_payment_date`, under the same rule.
	`db.set_value`, not a save: this is a copy of the payment's date, not an edit to the tax, so the
	row's challan lock and recount hooks have nothing to say about it.
	"""
	value = doc.get("payment_date") if doc.get("status") == PAID else None
	name = doc.get("payment_tds") or existing_deduction(doc.name)
	if name:
		frappe.db.set_value(TDS_DOCTYPE, name, "payment_date", value, update_modified=False)


def record_deduction(doc, *, payment_approved_on: str | None = None, update_modified: bool = True) -> str | None:
	"""Withhold tax from one approved payment AT THE VENDOR'S CURRENT RATE. The forward path.

	⚠️ EXCEPT A WORK ORDER CHEQUE (ADR-0035 Amendment D): its tax is what the cheque left off the request
	(`_record_cheque_deduction`), so the payment, its cheque and the bank line agree.

	IDEMPOTENT: an already-recorded payment returns the existing row untouched. This is reached from
	two hooks and several approval routes (auto-approve at insert, CEO approve, CEO bulk approve, a
	split's approved half), and a payment can legitimately be saved again while sitting in
	`Approved`.

	⚠️ FOR HISTORY, USE `write_deduction` WITH THE STORED FIGURE INSTEAD -- see its docstring. The
	vendor's rate is the right source only for a deduction being taken NOW.

	`update_modified=False` writes the net amount WITHOUT stamping the payment's `modified` /
	`modified_by`. It exists for the one-off backfill
	(`patches/v3_0/backfill_sr_payment_tds_deductions.py`). Three reasons a backfill wants it off --
	a bumped `modified` raises `TimestampMismatchError` under anyone holding the payment open, it
	records a human editor for a change no human made, and every touched row would jump to the top
	of a list sorted by `modified`.
	"""
	# A Work Order cheque: the tax is what its cheque left off the request, never the rate that day
	# (ADR-0035 Amendment D). Local import: the cheques service imports this module.
	from nirmaan_stack.services.cheques.payment_mode import wo_cheque_amount

	cheque_amount = wo_cheque_amount(doc)
	if cheque_amount is not None:
		return _record_cheque_deduction(
			doc, cheque_amount, payment_approved_on=payment_approved_on, update_modified=update_modified
		)

	rate = vendor_rate(doc.get("vendor"))
	if rate is None:
		return None

	gross = flt(doc.get("amount"))
	if gross <= 0:
		return None

	return write_deduction(
		doc,
		tds_amount=tds_on(gross, rate),
		tds_percentage=rate,
		# `None` on the hook path -> today, which IS the approval day there. The backfill passes the
		# historical approval date instead, so a record always carries the day it was decided.
		#
		# ⚠️ THE ALREADY-RUN BACKFILL PATCH STILL CALLS THIS WITH THE OLD KEYWORD `deducted_on=`.
		# `patches/` is append-only history and that patch has run everywhere, so it is left alone;
		# it would only raise on a fresh site that replays the whole patch log, which this repo
		# never does (new environments restore a backup, and the Patch Log travels with it).
		payment_approved_on=payment_approved_on,
		update_modified=update_modified,
		# ⚠️ DECIDED HERE, ON THE ONE PATH EVERY APPROVAL SHARES -- single approve and a split's
		# approved half (`on_update`), auto-approve (`after_insert`) and bulk approve
		# (`_record_bulk_deductions`) all arrive through this function, so none can reduce a
		# company-borne payment that another would leave whole.
		# Stored on the row: from here on the row, not the categories, says who bore this tax.
		borne_by=(
			BORNE_BY_COMPANY
			if is_company_borne(doc.get("document_type"), doc.get("document_name"))
			else BORNE_BY_VENDOR
		),
	)


def _record_cheque_deduction(doc, cheque_amount: float, *, payment_approved_on, update_modified) -> str | None:
	"""`record_deduction` for a Work Order cheque payment (ADR-0035 Amendment D, rule 2): the cheque is
	already written, so approval withholds what it left off the request, and the payment's net IS the cheque.

	* cheque below the request -> the difference, borne by the VENDOR (`tds_left_off_cheque`), at the rate it
	  works out to. ₹30,000 requested on a ₹29,400 cheque -> ₹600 at 2%, payment ₹29,400, whatever the
	  vendor's rate is today (owner, 2026-11-30, Q1).
	* cheque for the whole request (within ₹2) -> the payment stays whole. If the vendor has a rate today, the
	  tax is recorded on top as COMPANY-borne: a Miscellaneous / Transportation Work Order, as for any payment,
	  a request that chose Company (`payment_cheque.refuse_unless_wo_cheque_matches`), or a vendor who had no
	  rate at the request (owner, 2026-11-30, Q2). No rate -> nothing recorded.
	"""
	# Local import: the forecast module imports this one. The same `cheque_figures` the approve dialogs and
	# the Work Order page preview, so what they show is what approval records.
	from nirmaan_stack.services.tds_forecast import cheque_figures

	gross = flt(doc.get("amount"))
	if gross <= 0:
		return None
	answer = cheque_figures(gross, cheque_amount, vendor_rate(doc.get("vendor")))
	if not answer:
		return None
	if doc.get_doc_before_save() is None:
		# Born Approved, in `after_insert`: the netting below loads a doc-before-save at the request, which the
		# insert's own `on_update` would read as an edit (`NO_RESTATE_FLAGS`). A later save loads its own.
		doc.flags[TDS_FROM_CHEQUE_FLAG] = True
	return write_deduction(
		doc,
		tds_amount=answer["tds"],
		tds_percentage=answer["rate"],
		payment_approved_on=payment_approved_on,
		update_modified=update_modified,
		borne_by=answer["borne_by"],
	)


def record_deduction_if_eligible(doc) -> str | None:
	"""`record_deduction` behind `is_deductible`. The one call the controller makes.

	⚠️ IT MUST NEVER RAISE INTO THE APPROVAL. Withholding tax is bookkeeping that rides ALONGSIDE
	an approval a person just performed; a failure here must not roll back the approval itself or
	surface to the approver as a failed action. It is logged and swallowed, exactly as the
	controller already treats its notification fan-out and as `_post_split_side_effects` treats the
	split's side effects. The row is recoverable -- re-saving the approved payment records it.
	"""
	if not is_deductible(doc):
		return None
	try:
		return record_deduction(doc)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"TDS deduction failed for {doc.name}")
		return None


def total_tds_of(document_type: str, document_name: str, exclude_payment: str | None = None) -> float:
	"""Tax withheld on the PAID payments of one parent document.

	⚠️ `Paid` ONLY, MIRRORING `amount_paid`. The two totals are recomputed in the same pass and
	must describe the same population, or a Service Request reports tax withheld on money it has
	not paid. A deduction recorded at `Approved` therefore sits in the ledger but OUTSIDE this
	total until its payment is fulfilled -- which is also when the tax is actually remitted.

	⚠️ ONE JOINED AGGREGATE, NEVER "read the payment names then filter on `name in [...]`". That
	shape is what tripped PostgreSQL's sqlparse token ceiling in production on the data-table reads,
	and it fails only once a parent has enough payments -- i.e. never in a test.

	`exclude_payment` mirrors the one `recount_orders` / `write_amount_paid` take: during `on_trash` the
	row is still in the database, so a total that did not exclude it would keep counting tax
	withheld on a payment that is being deleted.
	"""
	if not document_type or not document_name:
		return 0.0
	if document_type not in DEDUCTIBLE_PARENTS:
		return 0.0

	conditions = ""
	params = [document_type, document_name, PAID]
	if exclude_payment:
		conditions = " AND p.name <> %s"
		params.append(exclude_payment)

	rows = frappe.db.sql(
		f"""
		SELECT COALESCE(SUM(d.tds_amount), 0)
		FROM "tabPayment TDS Deduction" d
		INNER JOIN "tabProject Payments" p ON p.name = d.project_payment
		WHERE p.document_type = %s
		  AND p.document_name = %s
		  AND p.status = %s{conditions}
		""",
		tuple(params),
	)
	return flt(rows[0][0]) if rows else 0.0


def sync_total_tds(document_type: str, document_name: str, exclude_payment: str | None = None) -> float:
	"""Recompute and store the parent's `total_tds`. No-ops for a ledger that has no such field.

	⚠️ `set_value`, LIKE `amount_paid` BESIDE IT. `total_tds` is a derived field on the parent and
	writing it through `doc.save()` would fire the parent's own `doc_events` on every payment
	settlement -- which is exactly what the sibling write avoids. The repo's raw-write rule is
	satisfied the same way it is there: this recomputes from source, so any later ordinary save
	leaves the value unchanged and a reconcile pass can always prove it.
	"""
	if document_type not in DEDUCTIBLE_PARENTS:
		return 0.0

	total = total_tds_of(document_type, document_name, exclude_payment=exclude_payment)
	frappe.db.set_value(document_type, document_name, "total_tds", total)
	return total
