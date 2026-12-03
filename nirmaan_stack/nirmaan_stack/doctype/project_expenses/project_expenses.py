# Copyright (c) 2025, Nirmaan (Stratos Infra Technologies Pvt. Ltd.) and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from nirmaan_stack.services.expense_bills.expense_vendor import keep_bill_vendor, release_bill_vendor
from nirmaan_stack.services.expense_decision import apply_starting_status, guard_hand_save
from nirmaan_stack.services.expense_type_ledger import check_expense_type


class ProjectExpenses(Document):
	def validate(self):
		# A save from a copy read before a bill set the vendor keeps it (#1823); before the hand-save guard, so a
		# person is not refused for a field they never changed.
		keep_bill_vendor(self)
		# What a person may write by hand: no status (story 42), and only Accounts edit (story 50).
		guard_hand_save(self)
		# A vendor a bill set that this save changes is the person's from now on (#1823).
		release_bill_vendor(self)
		# The type must belong in this ledger (#1496). On every save; it asks only when the row is
		# new or its type changed.
		check_expense_type(self)
		# A new row's status (the amount rule and the Raiser's own step) is decided in ONE place,
		# shared with Non Project Expenses and previewed by `convert.target_status` (#1497).
		apply_starting_status(self)
