import frappe
from frappe import _
from typing import Dict, Optional, Union

from nirmaan_stack.services.payees.choosing import choose_payee
from nirmaan_stack.services.payees.writer import unless_duplicate
from nirmaan_stack.services.role_profiles import assert_vendor_payee_access
from nirmaan_stack.services.vendor_gstin import normalize_gstin
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR


@frappe.whitelist(methods=["POST"])
def create_vendor_and_address(
    # ⚠️ `int` / `float` ARE REQUIRED, not tidiness. Frappe validates a whitelisted
    # endpoint's annotations with pydantic and REJECTS THE WHOLE REQUEST on a
    # mismatch -- so once `tds_deduction_percentage` started arriving as a number,
    # the old `Dict[str, Union[str, None]]` failed every vendor creation with
    # "Input should be a valid string ... input_type=int". Any future non-string
    # field in this payload must be admitted here too.
    values: Dict[str, Union[str, int, float, None]],
    vendorType: str,
    service: bool,
    payee: Optional[str] = None,
    bank: Optional[Dict[str, Optional[str]]] = None,
    promote: Optional[str] = None,
) -> Dict[str, Union[int, str, dict, None]]:
    """
    Create New Vendor and Associated New Address entries, or promote an Expense Vendor.

    Args:
        values (Dict[str, Union[str, int, float, None]]): A dictionary mapping field
            names to values. Mostly strings; `tds_deduction_percentage` is numeric.
        vendorType (str): Vendor Type : Service | Material | Material & Service.
        service (bool): A flag indicating if the vendor is a service vendor.
        payee (str): "Use a payee already on record": the Active Payee to link the vendor to.
        bank (dict): "Enter new bank details": `{account_name, account_number, ifsc}`, made into a
            Payee by the Payee module (`services/payees/choosing.choose_payee`). Exactly one of
            `payee` / `bank` is required (spec #1420, #1425).
        promote (str): the Expense Vendor holding the form's GSTIN, when the user accepted the form's
            offer to promote it (#1821, spec #1812): the form is saved onto that Vendor, which keeps
            its ID (`_promote_vendor`). Without it, a GSTIN any Vendor holds is refused.

    The vendor's bank account is its Payee (ADR-0033); a Vendor holds no bank fields of its own. Who:
    `role_profiles.VENDOR_PAYEE_PROFILES`, for a new vendor and a promotion alike.

    A new vendor starts with NO categories: `tasks/vendor_category_sync.py` fills them in from the
    vendor's POs and Work Orders (owner, 21/09/2026). A stale client still sending the old category
    arguments is harmless -- Frappe drops arguments this function does not declare.

    Returns:
        Dict[str, Union[int, str]]: A dictionary containing the result of the operation.
            - "message": A success message if the operation was successful.
            - "error": An error message if the operation failed.
            - "status": 200 if the operation was successful, 409 when the bank details belong to
              a Payee already (nothing is created; "duplicate" is that Payee's summary), 400
              otherwise.
            - "vendor", "payee": the vendor's ID and its Payee, on success.
    """
    assert_vendor_payee_access(frappe.session.user)
    try:
        frappe.db.begin()
        vendor_doc, duplicate = unless_duplicate(
            lambda: _promote_vendor(promote, values, vendorType, payee, bank)
            if promote
            else _insert_vendor(values, vendorType, payee, bank)
        )
        if duplicate:
            return {"error": duplicate["message"], "status": 409, "duplicate": duplicate["duplicate"]}
        frappe.db.commit()

        message = "Vendor promoted successfully." if promote else "Vendor created successfully."
        return {"message": message, "status": 200, "vendor": vendor_doc.name, "payee": vendor_doc.payee}

    except frappe.ValidationError as e:
        frappe.db.rollback()
        return {"error": str(e), "status": 400}
    except Exception as e:
        frappe.db.rollback()
        return {"error": str(e), "status": 400}


def _insert_vendor(values, vendor_type, payee, bank):
    """The vendor's Address, its Payee (`choose_payee`) and the vendor itself. Never commits."""
    vendor_doc = frappe.new_doc("Vendors")
    vendor_doc.vendor_gst = values.get("vendor_gst")
    # Never None: the Vendors after_insert hook reads vendor_category["categories"].
    vendor_doc.vendor_category = {"categories": []}
    _fill_vendor(vendor_doc, values, vendor_type, payee, bank)
    vendor_doc.insert(ignore_permissions=True)
    return vendor_doc


def _promote_vendor(name, values, vendor_type, payee, bank):
    """Promote the Expense Vendor `name` into an ordinary Vendor of `vendor_type` (#1821, spec #1812): the
    same record and ID, with the form's address, contact, tax details and Payee written onto it exactly as
    onto a new vendor. Whatever links it (its bills) stays linked. Never commits.

    Refused unless `name` is an Expense Vendor holding the GSTIN the form was given: an ordinary Vendor is
    never overwritten, and a promotion never changes the GSTIN. The row is locked first, so two promotions
    of one Expense Vendor at once cannot both pass the type check."""
    vendor_doc = frappe.get_doc("Vendors", name, for_update=True)
    if vendor_doc.vendor_type != EXPENSE_VENDOR:
        frappe.throw(
            _("{0} ({1}) is not an Expense Vendor, so it cannot be promoted.").format(vendor_doc.vendor_name, name),
            title=_("Not an Expense Vendor"),
        )
    held = normalize_gstin(vendor_doc.vendor_gst)
    if not held or normalize_gstin(values.get("vendor_gst")) != held:
        frappe.throw(
            _("Promoting {0} keeps its GST {1}; the form gave another GST.").format(name, vendor_doc.vendor_gst),
            title=_("GST changed"),
        )
    if vendor_type == EXPENSE_VENDOR:
        frappe.throw(_("Choose the vendor type the Expense Vendor becomes."))
    _fill_vendor(vendor_doc, values, vendor_type, payee, bank)
    vendor_doc.save(ignore_permissions=True)
    return vendor_doc


def _fill_vendor(vendor_doc, values, vendor_type, payee, bank):
    """Write the Add Vendor form onto `vendor_doc`, new or promoted: a new Address, the type, contact, tax
    and MSME details, the opening credit and the Payee. Its GSTIN and categories are the caller's."""
    address_doc = frappe.new_doc("Address")
    address_doc.address_title = values.get("vendor_name")
    address_doc.address_type = "Shop"
    address_doc.address_line1 = values.get("address_line_1")
    address_doc.address_line2 = values.get("address_line_2")
    address_doc.city = values.get("vendor_city")
    address_doc.state = values.get("vendor_state")
    address_doc.country = "India"
    address_doc.pincode = values.get("pin")
    address_doc.email_id = values.get("vendor_email")
    address_doc.phone = values.get("vendor_mobile")
    address_doc.insert(ignore_permissions=True)

    vendor_doc.vendor_name = values.get("vendor_name")
    vendor_doc.vendor_nickname = values.get("vendor_nickname")
    vendor_doc.vendor_type = vendor_type
    vendor_doc.vendor_address = address_doc.name
    vendor_doc.vendor_city = address_doc.city
    vendor_doc.vendor_state = address_doc.state
    vendor_doc.vendor_contact_person_name = values.get("vendor_contact_person_name")
    vendor_doc.vendor_mobile = values.get("vendor_mobile")
    # Optional alternate number. Vendors doc only -- the Address doc carries a
    # single `phone`, which belongs to the primary contact.
    vendor_doc.vendor_alt_mobile = values.get("vendor_alt_mobile")
    vendor_doc.vendor_email = values.get("vendor_email")
    vendor_doc.vendor_pan = values.get("vendor_pan")
    # The default is applied HERE, not by the doctype: this builds the doc
    # field-by-field, so whatever this line assigns wins over the field default,
    # and an omitted key would write 0.
    #
    # ⚠️ Tested against `None`/`""`, NEVER `or` -- `0 or 2` is 2, so a vendor
    # deliberately set to 0% TDS would be silently saved at 2%. The form allows
    # 0 (the zod rule is `.min(0)`), so that value is reachable, not theoretical.
    # `Vendors.validate` then sets the PAN's rate over a 1% / 2% (services/vendor_tds.py).
    _tds = values.get("tds_deduction_percentage")
    vendor_doc.tds_deduction_percentage = 2 if _tds is None or _tds == "" else _tds
    vendor_doc.payee = choose_payee(payee, bank)
    # MSME (Udyam) details, optional but ID and certificate together (owner, 2026-11-19); `Vendors.validate`
    # checks them and stores the read data as JSON text, and
    # `on_update` attaches the certificate, uploaded before the vendor existed, to it.
    vendor_doc.msme_id = values.get("msme_id") or None
    vendor_doc.msme_attachment = values.get("msme_attachment") or None
    vendor_doc.autofill_all_entities_json = values.get("autofill_all_entities_json") or None
    vendor_doc.credit_limit = 50000
    vendor_doc.available_credit = 50000
