# Copyright (c) 2024, Abhishek and contributors
# For license information, please see license.txt

import json
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import getseries

from nirmaan_stack.services.outflow_import.concurrency import is_unique_refusal_by_index
from nirmaan_stack.services.vendor_code import vendor_code_from_gstin
from nirmaan_stack.services.vendor_gstin import normalize_gstin
from nirmaan_stack.services.vendor_msme import UDYAM_EXAMPLE, is_valid_udyam, normalize_udyam
from nirmaan_stack.services.vendor_tds import rate_to_store
from nirmaan_stack.services.vendor_types import EXPENSE_VENDOR, id_prefix, pan_from_gstin


class VendorGSTExistError(frappe.ValidationError):
	"""A Vendor save refused because another Vendor holds its GSTIN (#1815)."""


# The database's one-Vendor-per-GSTIN rule (#1815). Its name ends in `_key`, so Frappe's insert reads a
# violation of it as a unique-key one; `is_gstin_taken` recognises it by this name.
GSTIN_UNIQUE_INDEX = "vendors_one_per_gstin_key"


def normalized_gstin_sql(column: str) -> str:
	"""A GSTIN `column` in its normal form, in SQL: upper case, every space removed. The twin of
	`services/vendor_gstin.normalize_gstin`; change both together."""
	return rf"UPPER(REGEXP_REPLACE({column}, '\s', '', 'g'))"


# A Vendor's GSTIN in its normal form. The unique index is on this expression, so a lookup written
# with it uses the index.
NORMALIZED_GSTIN_SQL = normalized_gstin_sql("vendor_gst")


def is_gstin_taken(exc) -> bool:
	"""True when `exc` is a Vendor save refused because another Vendor holds the GSTIN: the
	`VendorGSTExistError` the save raises (its own check, or the unique index after a lost race), or the
	bare unique violation of `GSTIN_UNIQUE_INDEX` from a raw insert, known by the constraint's name
	(`outflow_import.concurrency.is_unique_refusal_by_index`), never by the error's text. After the index refused it the
	transaction is aborted: roll back (or to a savepoint) before reading the Vendor that holds it."""
	return isinstance(exc, VendorGSTExistError) or is_unique_refusal_by_index(exc, GSTIN_UNIQUE_INDEX)


@contextmanager
def _gstin_taken_as_a_refusal():
	"""A write the unique index refused (it lost a race `Vendors._validate_gstin_unique` cannot see) reads as
	the save's own refusal. The transaction is aborted by then, so the holder cannot be read to name it."""
	try:
		yield
	except Exception as exc:
		if isinstance(exc, VendorGSTExistError) or not is_gstin_taken(exc):
			raise
		frappe.throw(
			_("This GST is already registered to another vendor."),
			exc=VendorGSTExistError,
			title=_("GST already registered"),
		)


def vendors_sharing_a_gstin() -> dict:
	"""Normal-form GSTIN -> the IDs of the Vendors holding it, for each GSTIN two or more Vendors hold."""
	return {
		gstin: names
		for gstin, names in frappe.db.sql(
			f"""SELECT {NORMALIZED_GSTIN_SQL}, ARRAY_AGG(name ORDER BY name) FROM "tabVendors"
			    WHERE {NORMALIZED_GSTIN_SQL} <> ''
			    GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY 1"""
		)
	}


def ensure_one_vendor_per_gstin():
	"""The database's one-Vendor-per-GSTIN rule: a partial unique index on the normal-form GSTIN of every
	Vendor that has one. Blank GSTINs are outside it, so any number of Vendors may have none.

	REFUSES, NEVER HEALS: when Vendors already share a GSTIN, which one keeps it is a person's decision, so
	this names them and raises, and makes no index. `IF NOT EXISTS` matches by name: a change of the index's
	shape needs a patch that drops it first. Called by `on_doctype_update` and by
	`patches/v3_0/vendors_one_per_gstin.py`; the one owner of the index's shape."""
	shared = vendors_sharing_a_gstin()
	if shared:
		frappe.throw(
			_(
				"Cannot add the one-Vendor-per-GSTIN rule: {0} GSTIN(s) are held by more than one Vendor: {1}. "
				"Leave each GSTIN on one Vendor, then run the migration again."
			).format(len(shared), "; ".join(f"{gstin} ({', '.join(names)})" for gstin, names in shared.items())),
			title=_("Vendors share a GSTIN"),
		)
	frappe.db.sql(
		f"""CREATE UNIQUE INDEX IF NOT EXISTS "{GSTIN_UNIQUE_INDEX}"
		    ON "tabVendors" (({NORMALIZED_GSTIN_SQL}))
		    WHERE {NORMALIZED_GSTIN_SQL} <> ''"""
	)


def on_doctype_update():
	ensure_one_vendor_per_gstin()


def vendor_holding_gstin(gstin, exclude=None):
	"""The Vendor (`name`, `vendor_name`) that holds `gstin`, compared in normal form; `None` when none
	does or `gstin` is blank. `exclude` leaves out one Vendor (the one being saved)."""
	normal = normalize_gstin(gstin)
	if not normal:
		return None
	rows = frappe.db.sql(
		f"""SELECT name, vendor_name FROM "tabVendors"
		    WHERE {NORMALIZED_GSTIN_SQL} = %(gstin)s AND name != %(exclude)s
		    LIMIT 1""",
		{"gstin": normal, "exclude": exclude or ""},
		as_dict=True,
	)
	return rows[0] if rows else None


class Vendors(Document):
	def validate(self):
		self._expense_vendor_defaults()
		# The PAN sets the TDS rate when a vendor is created or its PAN / rate is edited: always 1% for
		# an Individual / HUF; anyone else keeps the rate the user set, 2% by default
		# (services/vendor_tds.py).
		# Every other save leaves the rate alone -- the 04:30 credit job saves every vendor nightly
		# and must not move anyone's rate.
		if self.is_new() or self.has_value_changed("vendor_pan") or self.has_value_changed("tds_deduction_percentage"):
			self.tds_deduction_percentage = rate_to_store(self.vendor_pan, self.tds_deduction_percentage)
		self._validate_msme()
		self._validate_gstin_unique()
		# Read from the GSTIN on every save, so it follows a GSTIN edit and blanks with it; whatever a
		# form sends is overwritten (services/vendor_code.py).
		self.vendor_code = vendor_code_from_gstin(self.vendor_gst) or None

	def on_update(self):
		self._attach_msme_file()

	def _expense_vendor_defaults(self):
		"""An Expense Vendor (spec #1812) takes its PAN from its GSTIN when it is created or its GSTIN
		changes, before the TDS rule below reads the PAN. It starts with an empty category list:
		the `after_insert` hook reads `vendor_category["categories"]`.

		It is never ordered from, so it starts with no credit (#1817): a credit limit of 0, not the
		doctype's 50,000, and the status a vendor the daily credit job never touched keeps, Active
		(no hold; `tasks/vendor_credit_update` skips it). A promotion gives it the opening credit of
		a new vendor (`api/create_vendor_and_address._fill_vendor`)."""
		if self.vendor_type != EXPENSE_VENDOR:
			return
		if self.is_new() or self.has_value_changed("vendor_gst"):
			self.vendor_pan = pan_from_gstin(self.vendor_gst) or self.vendor_pan
		if self.is_new():
			if not self.vendor_category:
				self.vendor_category = {"categories": []}
			self.credit_limit = 0
			self.credit_used = 0
			self.available_credit = 0
			self.vendor_status = "Active"

	def _validate_msme(self):
		"""MSME ID and certificate: optional, but they come together (owner, 2026-11-19), and the ID
		is a well-formed Udyam number (services/vendor_msme.py). Mirrors the forms' `refineMsmePair`.

		Checked only when either changes, so the nightly job that saves every vendor never trips on it.
		"""
		id_changed = self.is_new() or self.has_value_changed("msme_id")
		if id_changed:
			self.msme_id = normalize_udyam(self.msme_id) or None
			if self.msme_id and not is_valid_udyam(self.msme_id):
				frappe.throw(_("MSME ID must be a Udyam Registration Number, e.g. {0}.").format(UDYAM_EXAMPLE))
		if id_changed or self.has_value_changed("msme_attachment"):
			if self.msme_id and not self.msme_attachment:
				frappe.throw(_("Upload the MSME certificate for this MSME ID."))
			if self.msme_attachment and not self.msme_id:
				frappe.throw(_("Enter the MSME ID from the certificate."))
		# What Document AI read belongs to the certificate: it goes when the certificate goes. The
		# field is Long Text, like the invoices' `autofill_all_entities_json`: an object sent by the
		# form is stored as its JSON text.
		if not self.msme_attachment:
			self.autofill_all_entities_json = None
		elif isinstance(self.autofill_all_entities_json, (dict, list)):
			self.autofill_all_entities_json = json.dumps(self.autofill_all_entities_json, ensure_ascii=False)

	def _validate_gstin_unique(self):
		"""One GSTIN, one Vendor (#1815): refuse a GSTIN another Vendor holds, whatever its case or
		spacing. The Add / Edit Vendor forms check first and word it the same way (`vendorTaxIds.ts`).
		Two saves at once both pass this check; the unique index (`ensure_one_vendor_per_gstin`)
		refuses the later one. Checked only when the GSTIN changes, so the nightly credit job's save of
		every Vendor never trips on it."""
		if not (self.is_new() or self.has_value_changed("vendor_gst")):
			return
		holder = vendor_holding_gstin(self.vendor_gst, exclude=self.name)
		if holder:
			frappe.throw(
				_("This GST is already registered to {0} ({1}).").format(holder.vendor_name or holder.name, holder.name),
				exc=VendorGSTExistError,
				title=_("GST already registered"),
			)

	def db_insert(self, *args, **kwargs):
		with _gstin_taken_as_a_refusal():
			return super().db_insert(*args, **kwargs)

	def db_update(self, *args, **kwargs):
		with _gstin_taken_as_a_refusal():
			return super().db_update(*args, **kwargs)

	def _attach_msme_file(self):
		"""Attach the MSME certificate's File to this vendor.

		On New Vendor the certificate is uploaded before the vendor exists, so its File is
		unattached and private: only its uploader could open it. Frappe's own
		`attach_files_to_document` does this for `/files/...` URLs only, not the cloud storage
		app's. Only a File the current user uploaded is claimed, never someone else's.
		"""
		if not self.msme_attachment or not self.has_value_changed("msme_attachment"):
			return
		unattached = frappe.db.get_value(
			"File",
			{"file_url": self.msme_attachment, "attached_to_name": ("is", "not set"), "owner": frappe.session.user},
			"name",
		)
		if unattached:
			frappe.db.set_value(
				"File",
				unattached,
				{"attached_to_doctype": self.doctype, "attached_to_name": self.name, "attached_to_field": "msme_attachment"},
				update_modified=False,
			)

	def before_insert(self):
		# if not self.vendor_gst:
		# 	pass
		# else:
		# 	vendor_gsts = frappe.db.get_list("Vendors")
		# 	for vendor_gst in vendor_gsts:
		# 		vendor = frappe.get_doc("Vendors", vendor_gst)
		# 		if self.vendor_gst == vendor.vendor_gst:
		# 			frappe.throw(_("Vendor with this GST already exist."), exc=VendorGSTExistError)
		pass

	def autoname(self):
		# An Expense Vendor is VEN-Expense-####; every other type is numbered under its own name.
		prefix = id_prefix(self.vendor_type)
		self.name = f"{prefix}{getseries(prefix, 4)}"
	# def get_project_address(self):
	# 	address = frappe.get_doc("Address", self.vendor_address)
	# 	return {
	# 		"city":address.city,
	# 		"state":address.state
	# 	  }
