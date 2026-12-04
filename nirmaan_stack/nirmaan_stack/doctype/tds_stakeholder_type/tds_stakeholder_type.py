# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


class TDSStakeholderType(Document):
	"""One role a TDS Stakeholder has (a row of its Types table). The rules over the rows (at least one, each Type
	once) live on the parent, `TDSStakeholders.validate`."""


def on_doctype_update():
	# The setup boxes and the manager read every company's Types by `parent`. Frappe makes no parent index on a
	# child table here, and its default name `parent_index` is already taken in this schema (a PostgreSQL index
	# name is unique per schema), so the default call would silently create nothing: the name is explicit. See
	# `tds_items_child_table.on_doctype_update`. Idempotent.
	frappe.db.add_index("TDS Stakeholder Type", ["parent"], index_name="tds_stakeholder_type_parent_index")
