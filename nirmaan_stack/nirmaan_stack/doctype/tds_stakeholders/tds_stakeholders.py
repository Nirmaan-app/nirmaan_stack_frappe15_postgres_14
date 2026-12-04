# Copyright (c) 2026, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from nirmaan_stack.services.tds_stakeholders import fold_stakeholder_name


class TDSStakeholders(Document):
	"""One company the six TDS setup boxes pick from (the shared TDS Stakeholders list).

	A pick copies the name and a new copy of the logo into the project's own Project TDS Setting, so editing or
	deleting a stakeholder never changes a project already set up. Edit and delete are the Admin profile's only
	(`integrations/controllers/tds_stakeholders.has_permission`)."""

	def validate(self):
		self.stakeholder_name = (self.stakeholder_name or "").strip()
		self.name_key = fold_stakeholder_name(self.stakeholder_name)
		taken = frappe.db.get_value(
			"TDS Stakeholders", {"name_key": self.name_key, "name": ["!=", self.name]}, "stakeholder_name"
		)
		if taken:
			frappe.throw(_("{0} is already in the list. Pick it.").format(taken))
		self._fill_types_from_old_type()
		self._refuse_repeated_types()

	def _fill_types_from_old_type(self):
		"""A company may have several Types (owner, 2026-12-04). Until every writer sends Types (the add API, the
		seed, the app), a save with only the old single `stakeholder_type` gets it as its one Type row. Removed with
		that field."""
		if not self.get("types") and self.stakeholder_type:
			self.append("types", {"stakeholder_type": self.stakeholder_type})

	def _refuse_repeated_types(self):
		seen = set()
		for row in self.get("types") or []:
			if row.stakeholder_type in seen:
				frappe.throw(_("{0} is listed twice in Types.").format(row.stakeholder_type))
			seen.add(row.stakeholder_type)
