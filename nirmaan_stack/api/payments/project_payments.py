# nirmaan_stack/api/payments/project_payments.py

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, nowdate, today

from nirmaan_stack.constants.authorized_users import CEO_AUTHORIZED_USER
from nirmaan_stack.services.approval_raiser import raiser_level
from nirmaan_stack.services.approval_tiers import (
    TIER_AUTO_APPROVE_BELOW,
    TIER_L2_ABOVE,
    initial_status_for_raiser,
    is_auto_approved,
    steps_cleared_by_raiser,
)
from nirmaan_stack.services.order_payments import assert_within_work_order_limit
from nirmaan_stack.services.payment_steps import ROUTED_AT_REQUEST
from nirmaan_stack.services import cheque_payments, gst_payment_requests
from nirmaan_stack.services.tds_forecast import request_amount_as_stored
from nirmaan_stack.services.cheques import decide as cheque_decision
from nirmaan_stack.services.cheques.payment_rules import (
    CREDIT_TERM,
    credit_request_problem,
    payment_term_cheque_problem,
)
from nirmaan_stack.api.payments.payment_cheque import (
    cheque_header,
    expect_new_cheque,
    mark_credit_payment_cheque,
    put_on_new_cheque,
    refuse_unless_cheque_can_be_made,
    refuse_unless_wo_cheque_matches,
)
# api -> service is the one legal direction (ADR-0010). See `reference_guard.py`'s module
# docstring: this call site and `settle._assert_reference_is_free` must move together.
from nirmaan_stack.services.outflow_import.reference_guard import assert_reference_is_free
from nirmaan_stack.services.outflow_import.settle import recompute_latest_payment_date

# This constant is a good security practice
ALLOWED_DOCS = {"Procurement Orders", "Service Requests"}

# Payments strictly below this auto-approve straight to "Approved",
# bypassing the Requested → CEO Pending → Approved gates.
# Separate from PO_REVISION_AUTO_APPROVAL_THRESHOLD so the two can diverge.
# ⚠️ SUPERSEDED — the rule now lives in `services/approval_tiers.py` (15,000 auto),
# shared with the expense ledgers and mirrored in TypeScript by a parity test.
# The constant is KEPT only because the auto-approve COMMENT below quotes it and
# `services/payment_split.py` references it by name; nothing routes on it any more.
PAYMENT_AUTO_APPROVAL_THRESHOLD = 10001.0

def _route_new_payment(amount, raiser: str | None = None):
    """`(status, l1_cleared, ceo_cleared)` for a payment `raiser` (default: the SESSION USER) is raising.

    ⚠️ A step the raiser already holds is not asked of them again (owner, 2026-09-21): an L1
    approver's payment is born past L1, the CEO's past both -- `approval_tiers` owns the rule,
    `approval_raiser` knows who holds what. The auto band is unchanged. Both creation endpoints
    route through here so they cannot disagree.
    """
    level = raiser_level(raiser or frappe.session.user)
    status = initial_status_for_raiser(amount, TIER_L2_ABOVE, level)
    l1_cleared, ceo_cleared = steps_cleared_by_raiser(amount, TIER_L2_ABOVE, level)
    return status, l1_cleared, ceo_cleared


def tier_new_payment(amount, cheque, raiser: str | None = None):
    """`(auto_approve, status, l1_cleared, ceo_cleared)` for a new payment of `amount` that `raiser` (default:
    the session user) raises. A cheque payment (`cheque`, its cheque's header) is tiered on the CHEQUE amount
    (spec #1477, C3): one cheque is one decision. Small payments auto-approve; a negative refund never does."""
    tier_amount = cheque.amount if cheque else amount
    return (is_auto_approved(tier_amount), *_route_new_payment(tier_amount, raiser))


def _stamp_raiser_approval(pay, l1_cleared: bool, ceo_cleared: bool) -> None:
    """Date the steps the raiser stood in for, like a person's approval -- NOT `auto_approved`."""
    if l1_cleared:
        pay.approval_date = nowdate()
    if ceo_cleared:
        pay.ceo_approval_date = nowdate()


def _comment_raiser_approval(pay, ceo_cleared: bool, raiser: str | None = None) -> None:
    pay.add_comment("Comment", _("Approved at request: raised by {0}, who holds {1}.").format(
        frappe.utils.get_fullname(raiser or frappe.session.user),
        _("L1 and CEO approval") if ceo_cleared else _("L1 approval")))


def _assert_within_po_balance(src, amount):
    """A PO request: value incl. GST − Paid − open requests − Reconciliation Pending, ₹10 tolerance."""
    from nirmaan_stack.services.finance import po_available_balance, po_balance_refusal

    problem = po_balance_refusal(po_available_balance(src), amount)
    if problem:
        frappe.throw(problem)


def insert_requested_payment(src, amount, gst_payment: bool, payload: dict, *, gst_request=None):
    """Insert a requested payment on PO / Work Order `src`, routed as its raiser raises it.

    `(pay, cheque_name, status)`. The one insert behind Request Payment and the approval of a GST
    Payment Request (`api/payments/gst_payment_requests`), so the two route, auto-approve, comment and
    put a cheque on alike. The caller has checked the order's limit and commits; nothing is committed
    here. The raiser is the session user, or `gst_request`'s requester when an approved request makes the
    payment: owned by them (`gst_payment_requests.link_payment`, at `after_insert`), with no switch of the
    session user. An approved request's payment is NOT routed by amount: the decider's approval is its only
    one, so it is born Approved (`gst_payment_requests.approved_payment_route`, ADR-0030 Amendment B).
    """
    raiser = gst_request.owner if gst_request else None
    # Before the insert: its `after_insert` commits, so a refusal after it would come too late.
    cheque = cheque_header(payload, vendor=src.vendor)
    refuse_unless_cheque_can_be_made(cheque)
    # A Work Order cheque the requester chose the company bears the TDS of: written for the whole amount.
    company_bears_tds = refuse_unless_wo_cheque_matches(
        src, amount, gst_payment, cheque, tds_by_company=bool(cint(payload.get("tds_by_company")))
    )

    # ── create payment doc  (ACID wrapper) ─────────────────────────
    # Small payments auto-approve; negative refunds (amount < 0) always go
    # through manual review, hence the strict `0 < amount` lower bound.
    if gst_request:
        auto_approve, status, l1_cleared, ceo_cleared = gst_payment_requests.approved_payment_route()
    else:
        auto_approve, status, l1_cleared, ceo_cleared = tier_new_payment(amount, cheque, raiser)

    pay = frappe.new_doc("Project Payments")
    pay.update({
        "document_type" : src.doctype,
        "document_name" : src.name,
        "project"       : src.project,
        "vendor"        : src.vendor,
        "amount"        : request_amount_as_stored(amount),
        "status"        : status,
        "is_gst_payment": 1 if gst_payment else 0,
        **_mode_fields(payload),
    })
    if auto_approve:
        pay.auto_approved = 1   # mark so auto-approvals are distinguishable from manual ones
        pay.approval_date = nowdate()
        pay.ceo_approval_date = nowdate()
    else:
        _stamp_raiser_approval(pay, l1_cleared, ceo_cleared)
    # Checked by the caller against the amount AS REQUESTED; the insert validation must not check the
    # rounded figure again and refuse what the caller just allowed.
    pay.flags.work_order_limit_checked = True
    # Routed above by the raiser's level (`tier_new_payment`), on the requested amount or the cheque's.
    pay.flags[ROUTED_AT_REQUEST] = True
    if gst_request:
        # The request's name: `after_insert` links it and gives the payment its requester as owner.
        pay.flags[gst_payment_requests.FROM_GST_REQUEST] = gst_request.name
    expect_new_cheque(pay, cheque)
    pay.insert(ignore_permissions=bool(gst_request))

    if auto_approve:
        pay.add_comment("Comment", _("Auto-approved: amount below {0}.").format(
            frappe.format_value(TIER_AUTO_APPROVE_BELOW, "Currency")))
    elif l1_cleared and not gst_request:
        # An approved GST request's payment is commented by the approval itself, naming the decider.
        _comment_raiser_approval(pay, ceo_cleared, raiser)

    if company_bears_tds:
        # Who chose it, on the payment's timeline: the approver sees the tax on top in the approve dialog.
        pay.add_comment("Comment", _("TDS borne by the company: the cheque is written for the whole {0}.").format(
            frappe.format_value(pay.amount, "Currency")))

    cheque_name = put_on_new_cheque(pay.name, cheque)
    return pay, cheque_name, status


@frappe.whitelist()
def create_payment_request_for_service(data: str) -> str:
    """
    Create a new Project Payments doc in a single transaction.

    Args:
        data (json str) = {
            "doctype" : "Procurement Orders" | "Service Requests",
            "docname": "<PO/000/00000/25-26>",
            "amount" : 12345.67,
            "is_gst_payment": 0 | 1,                        # Work Orders only; base when absent
            "mode_of_payment": "Online" | "Cheque",           # optional, Online when absent
            # A cheque (#1414) -- the payment gets its own new one-line Cheque:
            "bank": "ICICI Bank" | "Others", "bank_name": "...",  # bank_name for Others only
            "cheque_no": "...", "cheque_date": "YYYY-MM-DD",
            "cheque_amount": 9800.0,                           # what the cheque is written for
            "cheque_attachment": "/private/files/..."          # the cheque photo, required
        }
    Returns: JSON string { "name": "<PAY-00042-087>", "cheque": "<CHQ-26-00001>" | null }
    A bank + cheque number already recorded refuses the whole request (`DuplicateChequeError`).
    """
    payload = frappe.parse_json(data)
    doctype = payload.get("doctype")
    docname = payload.get("docname")
    amount  = flt(payload.get("amount"))

    if doctype not in ALLOWED_DOCS:
        frappe.throw(_("Not allowed for doctype {0}").format(doctype))

    # Zero has no business meaning. A negative amount is refused on a Work Order by its limit check
    # below (money coming back is a Vendor Refund, #1488); a PO still allows one.
    if amount == 0:
        frappe.throw(_("Amount cannot be zero"))

    # A Work Order payment is a base payment or a GST payment, never a mix (ADR-0030).
    gst_payment = bool(frappe.utils.cint(payload.get("is_gst_payment")))
    if gst_payment and doctype != "Service Requests":
        frappe.throw(_("A GST payment can only be requested on a Work Order."))
    # Every person's GST is approved in GST Requests first (`request_gst_payment`), an Accountant's own too.
    if gst_payment and not gst_payment_requests.raises_gst_directly(frappe.session.user):
        frappe.throw(_("A GST payment is approved in GST Requests first: send it to the Accountant."),
                     title=_("Accountant approval needed"))

    # ── fetch source document inside the txn ───────────────────────
    src = frappe.get_doc(doctype, docname)

    if doctype == "Service Requests":
        assert_within_work_order_limit(src, amount, gst_payment)
    else:
        _assert_within_po_balance(src, amount)

    pay, cheque_name, status = insert_requested_payment(src, amount, gst_payment, payload)
    frappe.db.commit()

    # A cheque born Approved (the auto band, or a raiser who holds the approval) goes straight
    # on to Reconciliation Pending, in its own transaction now that the approval (and its TDS)
    # is on disk.
    if status == "Approved" and cheque_payments.is_cheque(pay):
        cheque_payments.commit_move_to_reconciliation(pay.name)

    return frappe.as_json({"name": pay.name, "cheque": cheque_name})

@frappe.whitelist()
def create_project_payment(
    doctype: str,
    docname: str,
    vendor: str,
    amount: float,
    project: str,
    ptname: str,
    mode_of_payment: str | None = None,
    cheque_no: str | None = None,
    cheque_date: str | None = None,
    bank: str | None = None,
    bank_name: str | None = None,
    cheque_amount: float | None = None,
    cheque_attachment: str | None = None,
):
    """
    Creates a new "Project Payments" doc AND updates the source PO Payment Term row
    to establish the link. This is the primary function called by the frontend.

    In Cheque mode (#1414) the payment gets its own new one-line Cheque, made from `bank`
    (+ `bank_name` for Others), `cheque_no`, `cheque_date`, `cheque_amount` and the photo
    `cheque_attachment`; the reply names it as `cheque`. A bank + cheque number already recorded
    refuses the whole request (`DuplicateChequeError`) and creates nothing.

    Uses a two-phase approach to ensure atomicity:
    1. Validate and update the PO term status first (prevents duplicate requests)
    2. Create the payment document and establish the link
    """
    try:
        # --- Step 1: Input Validation ---
        if doctype not in ALLOWED_DOCS:
            frappe.throw(_("Not allowed for doctype {0}").format(doctype))
        is_cheque = (mode_of_payment or "").strip() == cheque_payments.MODE_CHEQUE
        # No Work Order cheque here: this endpoint skips Rule 1 (`refuse_unless_wo_cheque_matches`).
        problem = payment_term_cheque_problem(doctype, is_cheque=is_cheque)
        if problem:
            frappe.throw(_(problem))

        amount = flt(amount)
        if amount <= 0:
            frappe.throw(_("Amount must be greater than zero."))

        # --- Step 2: Verify the PO term exists and is in a valid state ---
        term_details = frappe.db.get_value(
            "PO Payment Terms",
            ptname,
            ["term_status", "project_payment", "payment_type", "due_date"],
            as_dict=True
        )

        if not term_details:
            frappe.throw(_("Payment term not found. Please refresh and try again."))

        # Prevent duplicate payment requests - only "Created" status allowed
        if term_details.get("term_status") != "Created":
            frappe.throw(_(
                "This payment term is already in '{0}' status and cannot be requested again."
            ).format(term_details.get("term_status")))

        if term_details.get("project_payment"):
            frappe.throw(_("This payment term already has a linked payment request."))

        # --- Step 2.5: Due date validation for Credit payment terms ---
        # Before the due date only a cheque dated on or after it (owner, 2026-10-31).
        is_credit_term = term_details.get("payment_type") == CREDIT_TERM
        if is_credit_term:
            problem = credit_request_problem(
                due_date=term_details.get("due_date"),
                today=today(),
                is_cheque=is_cheque,
                cheque_date=cheque_date,
            )
            if problem:
                frappe.throw(_(problem))

        # --- Step 3: Financial Validation ---
        src = frappe.get_doc(doctype, docname)
        _assert_within_po_balance(src, amount)

        # --- Step 3b: the cheque, checked BEFORE the insert (its `after_insert` commits) ---
        cheque = cheque_header({
            "mode_of_payment": mode_of_payment,
            "bank": bank,
            "bank_name": bank_name,
            "cheque_no": cheque_no,
            "cheque_date": cheque_date,
            "cheque_amount": cheque_amount,
            "cheque_attachment": cheque_attachment,
        }, vendor=src.vendor)
        refuse_unless_cheque_can_be_made(cheque)

        # --- Step 4: Create the payment document (small ones skip both gates) ---
        auto_approve, status, l1_cleared, ceo_cleared = tier_new_payment(amount, cheque)

        pay = frappe.new_doc("Project Payments")
        pay.update({
            "document_type": doctype,
            "document_name": docname,
            "project": project,
            "vendor": vendor,
            "amount": round(amount, 2),
            "status": status,
            **_mode_fields({
                "mode_of_payment": mode_of_payment,
                "cheque_no": cheque_no,
                "cheque_date": cheque_date,
            }),
        })
        if auto_approve:
            pay.auto_approved = 1   # mark so auto-approvals are distinguishable from manual ones
            pay.approval_date = nowdate()
            pay.ceo_approval_date = nowdate()   # both gates cleared by the rule
        else:
            _stamp_raiser_approval(pay, l1_cleared, ceo_cleared)

        # Routed above by the raiser's level (`tier_new_payment`), on the amount or the cheque's.
        pay.flags[ROUTED_AT_REQUEST] = True
        # This insert will trigger the 'after_insert' hook, which routes
        # notifications by status (auto-approved → accountants + admin record note).
        expect_new_cheque(pay, cheque)
        pay.insert(ignore_permissions=True)

        if auto_approve:
            pay.add_comment("Comment", _("Auto-approved: amount below {0}.").format(
                frappe.format_value(TIER_AUTO_APPROVE_BELOW, "Currency")))
        elif l1_cleared:
            _comment_raiser_approval(pay, ceo_cleared)

        # --- Step 4b: a cheque payment goes on its own new one-line Cheque ---
        cheque_name = put_on_new_cheque(pay.name, cheque)
        if cheque_name and is_credit_term:
            mark_credit_payment_cheque(cheque_name)

        # --- Step 5: Update the PO Payment Term row, mirroring the payment status ---
        # This establishes the bidirectional relationship.
        frappe.db.set_value(
            "PO Payment Terms",
            ptname,
            {
                "term_status": status,
                "project_payment": pay.name
            }
        )

        # --- Step 5b: a cheque born Approved goes on to Reconciliation Pending ---
        # AFTER the term row is written, so the move's own save carries the term to
        # Reconciliation Pending too (the line above would otherwise put it back to Approved).
        if status == "Approved" and cheque_payments.is_cheque(pay):
            frappe.db.commit()
            cheque_payments.commit_move_to_reconciliation(pay.name)

        # --- Step 6: Return success ---
        return {
            "status": 200,
            "message": f"Payment {pay.name} has been requested.",
            "cheque": cheque_name,
        }

    except frappe.DoesNotExistError:
        frappe.throw(_("A required document could not be found. Please check the details and try again."))
    except frappe.ValidationError:
        # Re-raise validation errors (like our custom throws) without wrapping
        raise
    except Exception as e:
        frappe.log_error(frappe.get_traceback(), "Create Project Payment Failed")
        frappe.throw(_("An unexpected error occurred: {0}").format(str(e)))



@frappe.whitelist()
def ceo_approve_payment(payment_id: str, approved_amount=None) -> dict:
    """
    Promotes a "CEO Pending" payment to "Approved".
    Only the hardcoded CEO user (see authorized_users.CEO_AUTHORIZED_USER) may call this.

    ``approved_amount`` ABSENT (or equal to the full amount) => the original
    behaviour, byte-identical: flip the status, stamp the date, and let the
    on_update hook notify accountants and sync the PO term.

    ``approved_amount`` SMALLER => a PARTIAL approval. The payment is SPLIT: the
    typed figure is approved and the balance becomes a new payment left at "CEO
    Pending" (plus its own PO term row), so nothing owed is ever silently
    dropped. See services/payment_split.py — it owns the locks, the savepoint
    and the term rows; this endpoint owns the permission gate, the commit and
    the notifications, per the thin-orchestrator rule (ADR-0010 B4).

    ONE endpoint deliberately covers both paths so the CEO gate and the
    "must be CEO Pending" guard are defined exactly once.
    """
    if frappe.session.user != CEO_AUTHORIZED_USER:
        frappe.throw(_("Only the authorised CEO user can perform this action."), frappe.PermissionError)

    # Whitelisted args arrive as strings; "" and None both mean "not supplied".
    wants_partial = approved_amount not in (None, "")

    if wants_partial:
        current_amount = flt(frappe.db.get_value("Project Payments", payment_id, "amount"))
        requested = flt(approved_amount)
        # Approving the whole thing is not a split — fall through to the plain
        # path so a rounding-equal figure can never mint a zero-value remainder.
        if requested >= current_amount:
            wants_partial = False

    if wants_partial and cheque_payments.is_cheque(frappe.get_doc("Project Payments", payment_id)):
        frappe.throw(_(
            "A cheque payment can't be part-approved: the cheque is written for the full amount. "
            "Approve it in full or reject it."
        ))

    if wants_partial:
        from nirmaan_stack.services.payment_split import split_and_approve

        result = split_and_approve(payment_id, flt(approved_amount))

        # Commit BEFORE notifying (bulk_actions fix E7): a push notification
        # must never reference state a later failure could still roll back.
        frappe.db.commit()

        _post_split_side_effects(result)

        return {
            "status": "success",
            "message": _("{0} approved. {1} left pending as {2}.").format(
                frappe.format_value(result["approved_amount"], "Currency"),
                frappe.format_value(result["remainder_amount"], "Currency"),
                result["remainder_payment"],
            ),
            "data": result,
        }

    # A payment on a Payment cheque is approved with every other payment on it, all or none
    # (#1480, spec #1477): `services/cheques/decide.py`.
    if cheque_decision.cheque_of(payment_id):
        result = cheque_decision.approve(payment_id, stage=cheque_decision.STAGE_CEO, user=frappe.session.user)
        frappe.db.commit()
        return {
            "status": "success",
            "message": _("All {0} payments on cheque {1} approved and moved to Reconciliation Pending.").format(
                len(result["payments"]), result["cheque_no"]
            ),
            "data": result,
        }

    pay = frappe.get_doc("Project Payments", payment_id)

    if pay.status != "CEO Pending":
        frappe.throw(_("Payment is not awaiting CEO approval (current status: {0})").format(pay.status))

    pay.status = "Approved"
    pay.ceo_approval_date = nowdate()
    pay.save()

    if cheque_payments.is_cheque(pay):
        frappe.db.commit()
        if cheque_payments.commit_move_to_reconciliation(pay.name):
            return {"status": "success", "message": _("Cheque payment approved and moved to Reconciliation Pending.")}

    return {"status": "success", "message": _("Payment forwarded for fulfilment.")}


def _post_split_side_effects(result: dict) -> None:
    """Notify + audit AFTER the split has committed. Best effort, never fatal.

    The split itself is already on disk by the time this runs, so a failure here
    must not surface as a failed approval — it is logged and swallowed, exactly
    as bulk_actions treats its summary notifications and rejection comments.
    """
    try:
        # Local import: the controller imports from api.vendor_credit, so keeping
        # this off module scope avoids growing the import graph at load time.
        from nirmaan_stack.integrations.controllers.project_payments import (
            _notify_accountants_payment_ready,
        )

        approved_doc = frappe.get_doc("Project Payments", result["approved_payment"])
        _notify_accountants_payment_ready(approved_doc)
    except Exception:
        frappe.log_error(
            title=f"Payment Split Notification Error ({result.get('approved_payment')})",
            message=frappe.get_traceback(),
        )

    # Provenance on BOTH halves. `split_from` is the machine-readable link; these
    # comments are what a human reads on the timeline without joining anything.
    approved_txt = frappe.format_value(result["approved_amount"], "Currency")
    remainder_txt = frappe.format_value(result["remainder_amount"], "Currency")
    original_txt = frappe.format_value(result["original_amount"], "Currency")

    for name, text in (
        (result["approved_payment"], _(
            "Partially approved: {0} of {1}. The balance of {2} carried forward as {3}."
        ).format(approved_txt, original_txt, remainder_txt, result["remainder_payment"])),
        (result["remainder_payment"], _(
            "Balance of {0} carried forward from {1}, of which {2} was approved."
        ).format(remainder_txt, result["approved_payment"], approved_txt)),
    ):
        try:
            frappe.get_doc("Project Payments", name).add_comment("Comment", text=text)
        except Exception:
            frappe.log_error(
                title=f"Payment Split Comment Error ({name})",
                message=frappe.get_traceback(),
            )


def _mode_fields(source: dict) -> dict:
    """The Mode of Payment fields off a request. The doctype's own validate checks them."""
    mode = (source.get("mode_of_payment") or "").strip() or cheque_payments.MODE_ONLINE
    if mode not in (cheque_payments.MODE_ONLINE, cheque_payments.MODE_CHEQUE):
        frappe.throw(_("Mode of Payment must be Online or Cheque."))
    if mode != cheque_payments.MODE_CHEQUE:
        return {"mode_of_payment": mode}
    return {
        "mode_of_payment": mode,
        "cheque_no": (source.get("cheque_no") or "").strip(),
        "cheque_date": source.get("cheque_date") or None,
    }


@frappe.whitelist()
def move_cheque_payment_to_reconciliation(payment_id: str) -> dict:
    """The single L1 approve writes `Approved` from the browser (`updateDoc`), so it has no server
    step of its own to finish a cheque in -- the browser calls this right after. It does nothing
    for an online payment or one not at `Approved`, so a repeated or stray call is harmless.
    """
    frappe.has_permission("Project Payments", "write", doc=payment_id, throw=True)
    return {"moved": cheque_payments.commit_move_to_reconciliation(payment_id)}


@frappe.whitelist()
def update_payment_request(data: str) -> str:
    """
    Fulfil or delete a Project Payments document.
    The on_update and on_trash hooks will handle syncing the PO status.
    """
    args = frappe.parse_json(data)
    action = args.get("action")
    name   = args.get("name")

    if action not in ("fulfil", "delete"):
        frappe.throw(_("Invalid action"))

    pay = frappe.get_doc("Project Payments", name)
    if action == "delete":
        # This calls the helper in this same file
        _delete_payment(pay)
    else:
        # This calls the helper in this same file
        _fulfil_payment(pay, args)

    return frappe.as_json({"status": "success"})


# ---------------- helpers for the API functions above ------------------------------

def _delete_payment(pay):
    """ Helper to delete a payment. The on_trash hook will handle reverting the PO status. """
    # This function is now very simple. It just deletes the document.
    # The on_trash hook in the other file will handle all the complex cleanup.
    pay.delete()


def _fulfil_payment(pay, args):
    """ Helper to fulfil a payment. The on_update hook will sync the 'Paid' status. """
    # Accepts BOTH gates of the two-step settlement (owner, 15 Sep 2026):
    #   Approved                -> the legacy one-step path, still used elsewhere
    #   Reconciliation Pending  -> the accountant already pressed "Mark as Done";
    #                              this call is the reconciliation that records the
    #                              UTR / date / proof and closes the row at Paid.
    # Anything else is still refused, so a Paid row cannot be fulfilled twice and a
    # Requested / CEO Pending one cannot skip its approval gate.
    if pay.status not in ("Approved", "Reconciliation Pending"):
        frappe.throw(_("Payment is not yet CEO-approved or has already been processed"))
    cheque_problem = cheque_decision.pay_alone_problem(pay.name)  # spec #1477: clearing the cheque pays it
    if cheque_problem:
        frappe.throw(_(cheque_problem), title=_("Paid by cheque"))

    utr = (args.get("utr") or "").strip()
    if not utr:
        frappe.throw(_("UTR is required"))

    # ⚠️ THE SAME GUARD THE IMPORT USES -- `services/outflow_import/reference_guard.py` (ADR-0020).
    # `transfer_id=None` because a manual fulfil has no transfer to check against, which reproduces
    # the strict rule this block used to spell inline. It must stay in step with the import's call:
    # if only one site learns about siblings, an accountant fulfilling by hand is refused on a UTR
    # the import wrote seconds earlier.
    #
    # ⚠️ OWN TAIL SENTENCE (fixed at review, Task 4): this screen has no transfer in view, so a
    # message naming one is not guidance, it is noise. Point at the fix that is actually available
    # here instead.
    assert_reference_is_free(
        utr, pay.name, tail="Use a different UTR, or correct the existing payment first."
    )

    pay.status        = "Paid"
    pay.utr           = utr
    pay.payment_date  = args.get("pay_date") or nowdate()

    # This save() call will trigger the on_update hook in the other file.
    pay.save()

    file_url = args.get("file_url")
    if file_url:
        _attach_file(pay, file_url)

    # The order is recounted, never saved (#1536, story 44): the payment's own `on_update` has just
    # recounted its Amount Paid, Total TDS and Amount Due (`recount_orders`), and its latest payment date is
    # re-read from its Paid payments here. Saving the whole PO / Work Order ran every one of its own checks,
    # so an unrelated problem on it (a broken link, a lifecycle lock) failed the payment. No `doc_events`
    # handler watches `latest_payment_date` (`settle.recompute_latest_payment_date`).
    recompute_latest_payment_date(pay.document_type, pay.document_name)


def _attach_file(pay, file_url: str):
    pay.payment_attachment = file_url
    # This second save is okay. The on_update hook is smart enough to not run again
    # because the status field has not changed.
    pay.save()

# ---Before Auto payment status Link ----

# import frappe
# from frappe import _
# from frappe.model.document import Document
# from frappe.utils import flt, nowdate

# # This constant is a good security practice
# ALLOWED_DOCS = {"Procurement Orders", "Service Requests"}

# @frappe.whitelist()
# def create_project_payment(doctype: str, docname: str, vendor: str, amount: float, project: str, ptname: str):
#     """
#     Creates a new "Project Payments" doc AND updates the source "PO Payment Terms" row
#     in a single, atomic transaction. This is the cleaned and corrected version.

#     Args:
#         doctype (str): The type of the source document (e.g., "Procurement Orders").
#         docname (str): The name of the source document (e.g., "PO/001").
#         vendor (str): The Vendor ID.
#         amount (float): The amount for the payment.
#         project (str): The Project ID.
#         ptname (str): The unique name of the 'PO Payment Terms' child row (e.g., a1b2c3d4).
#     """
#     try:
#         # --- Step 1: Input Validation ---
#         if doctype not in ALLOWED_DOCS:
#             frappe.throw(_("Not allowed for doctype {0}").format(doctype))
        
#         # Convert amount to float and validate
#         amount = flt(amount)
#         if amount <= 0:
#             frappe.throw(_("Amount must be greater than zero."))

#         # --- Step 2 (Optional but Recommended): Financial Validation ---
#         # This part of your logic is good, so we keep it.
#         # It ensures that the requested amount is valid against the PO's financials.
#         from nirmaan_stack.services.finance import (
#             get_source_document_financials,
#             get_total_paid,
#             get_total_pending
#         )
#         src = frappe.get_doc(doctype, docname) # We still need the doc for financial checks
#         totals = get_source_document_financials(src)
#         paid = get_total_paid(src)
#         pending = get_total_pending(src)
#         available = totals.get("payable_total") - paid - pending

#         frappe.logger().info(
#     f"Payment Request Calc for {docname}:"
# )
#         # Using a small epsilon for safe floating point comparison
#         # if amount > (available + 0.01):
#         #     frappe.throw(_(
#         #         "Maximum amount you can request is {0} (available balance)"
#         #     ).format(frappe.format_value(available, "Currency")))

#         # --- Step 3: Create the new "Project Payments" document ---
#         pay = frappe.new_doc("Project Payments")
#         pay.update({
#             "document_type": doctype,
#             "document_name": docname,
#             "project": project,
#             "vendor": vendor,
#             "amount": round(amount, 2),
#             "status": "Requested", # Payments should start as Draft before submission
#             # "source_payment_term": ptname # Link to the child row
#         })

#         pay.insert(ignore_permissions=True)

#         # --- Step 4: Update the original child row ---
#         # This is safe and efficient.
#         frappe.db.set_value(
#             "PO Payment Terms",         # The child DocType name
#             ptname,                     # The unique name of the row to update
#             {
#                 "status": "Requested",
#                 "project_payment": pay.name
#             }
#         )
        
#         # !!! CRITICAL: DO NOT use frappe.db.commit() here !!!
#         # Frappe will handle the transaction commit automatically.

#         # --- Step 5: Return a success response ---
#         return {
#             "status": 200,
#             "message": f"Payment for {pay.name} has been requested."
#         }
        
#     except frappe.DoesNotExistError as e:
#         frappe.throw(_("A required document could not be found. Please check the details and try again."))
#     except Exception as e:
#         frappe.log_error(frappe.get_traceback(), "Create and Update Payment Failed")
#         frappe.throw(_("An unexpected error occurred: {0}").format(str(e)))



# @frappe.whitelist()
# def update_payment_request(data: str) -> str:
#     """
#     Fulfil or delete a Project Payments document in ONE transaction.

#     Args (json str):
#     {
#       "action" : "fulfil" | "delete",
#       "name"   : "<PAY-00042-087>",
#       "utr"    : "...",            # required for fulfil
#       "pay_date": "2025-05-24",    # optional, defaults to today
#       "file_url"   : "..."         # optional, proof of payment
#     }
#     Returns: {"status":"success"}
#     """
#     args = frappe.parse_json(data)
#     action = args.get("action")
#     name   = args.get("name")

#     if action not in ("fulfil", "delete"):
#         frappe.throw(_("Invalid action"))

#     pay = frappe.get_doc("Project Payments", name)
#     if action == "delete":
#         _delete_payment(pay)
#     else:
#         _fulfil_payment(pay, args)

#     frappe.db.commit()
#     return frappe.as_json({"status": "success"})


# # ---------------- helpers --------------------------------------------------------
# def _delete_payment(pay):
#     # if pay.status != "Requested":
#     #     frappe.throw(_("Only 'Requested' payments may be deleted"))
#     pay.delete()

# def _fulfil_payment(pay, args):
#     if pay.status != "Approved":
#         frappe.throw(_("Payment is already processed or not approved"))

#     utr = (args.get("utr") or "").strip()
#     if not utr:
#         frappe.throw(_("UTR is required"))
    
#     dup = frappe.db.get_value(
#         "Project Payments",
#         {"utr" : utr},
#         "name"
#     )

#     if dup and dup != pay.name:
#         frappe.throw(f"UTR {utr} already exists in payment {dup}")

#     pay.status        = "Paid"
#     pay.utr           = utr
#     pay.payment_date  = args.get("pay_date") or nowdate()

#     pay.save()                    # row-level lock until commit

#     # optional proof upload
#     file_url = args.get("file_url")
#     if file_url:
#         _attach_file(pay, file_url)


# def _attach_file(pay, file_url: str):
#     pay.payment_attachment = file_url
#     pay.save()


