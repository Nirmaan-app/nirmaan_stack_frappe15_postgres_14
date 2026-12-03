"""Seed and read for `walk_expense_vendor_promote.py` (#1821), on the env DB.

    devenv.sh script <task> .claude/skills/verify/bin/expense_vendor_promote_db.py           # make a fresh one
    devenv.sh script <task> .claude/skills/verify/bin/expense_vendor_promote_db.py <vendor>  # read it back

Make: a new Expense Vendor through the `Vendors` document, as the app makes one from a bill (#1819), with a made-up
shop name and a made-up GSTIN with a correct check digit, and a Payee whose holder name matches the shop, so Add
Vendor's "Payees that look like this vendor" offers it (the IFSC lookup is answered offline, as in the tests).
Each run makes a new pair: a promotion is a one-way step. Read: the Vendor's ID, type, name, address, Payee and
Version count. Prints one JSON line.
"""

import json
import random
import string
import sys
from unittest import mock

import frappe

from nirmaan_stack.services.payees.writer import create_payee

CHARS = string.digits + string.ascii_uppercase


def made_up_gstin() -> str:
    body = "27" + "".join(random.choices("QXZ", k=5)) + "".join(random.choices(string.digits, k=4)) + "Q1Z"
    total = sum((CHARS.index(c) * (2 if i % 2 else 1)) // 36 + (CHARS.index(c) * (2 if i % 2 else 1)) % 36
                for i, c in enumerate(body))
    return body + CHARS[(36 - total % 36) % 36]


args = [a for a in sys.argv[1:] if not a.endswith(".py")]
if args:
    v = frappe.db.get_value("Vendors", args[0], ["name", "vendor_name", "vendor_type", "vendor_gst", "vendor_address",
                                                  "payee", "vendor_contact_person_name"], as_dict=True)
    address = frappe.db.get_value("Address", v.vendor_address, ["address_line1", "pincode"], as_dict=True) \
        if v and v.vendor_address else None
    print(json.dumps({"vendor": v, "address": address,
                      "vendors_with_gstin": frappe.get_all("Vendors", filters={"vendor_gst": v.vendor_gst}, pluck="name")
                      if v else []}, default=str))
else:
    tag = "".join(random.choices(string.ascii_uppercase, k=4))
    shop = f"Walk Hilltop Tiles {tag}"
    pincode = frappe.db.get_value("Pincodes", {}, "name", order_by="name asc")
    with mock.patch("nirmaan_stack.services.payees.ifsc.fetch_ifsc",
                    return_value={"BANK": "Walk Test Bank", "BRANCH": "Walk Branch"}):
        payee = create_payee(shop, "8" + "".join(random.choices(string.digits, k=13)), "WALK0PYE001").name
    doc = frappe.get_doc({"doctype": "Vendors", "vendor_name": shop, "vendor_type": "Expense Vendor",
                          "vendor_gst": made_up_gstin()}).insert(ignore_permissions=True)
    frappe.db.commit()
    print(json.dumps({"vendor": doc.name, "vendor_name": shop, "gstin": doc.vendor_gst, "pan": doc.vendor_pan,
                      "payee": payee, "pincode": pincode}))
