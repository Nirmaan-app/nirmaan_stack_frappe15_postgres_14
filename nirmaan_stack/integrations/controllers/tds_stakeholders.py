"""TDS Stakeholders access: every role that can open TDS setup reads and adds (the Nirmaan roles' rows grant read and
create); only Admin edits or deletes, and the Software Developer with it (ADR-0055: allowed wherever Admin is).

The role rows can't say "Admin only": System Manager, the role that holds write and delete, also rides on the PMO,
Project Lead, Estimates, HR and Design Lead profiles. A `has_permission` hook can only deny, so this narrows write and
delete to the Admin and Software Developer profiles (and the Administrator user) and leaves every other ptype to the
role rows.
"""

import frappe

from nirmaan_stack.services.role_profiles import ADMIN_PROFILE, DEVELOPER_PROFILE, has_role_profile

_ADMIN_ONLY = {"write", "delete", "cancel", "amend", "submit"}


def has_permission(doc, ptype=None, user=None, debug=False):
	"""Deny write and delete to anyone outside the Admin and Software Developer profiles; None leaves the role rows
	in charge."""
	if ptype not in _ADMIN_ONLY:
		return None
	return None if has_role_profile(user or frappe.session.user, (ADMIN_PROFILE, DEVELOPER_PROFILE)) else False
