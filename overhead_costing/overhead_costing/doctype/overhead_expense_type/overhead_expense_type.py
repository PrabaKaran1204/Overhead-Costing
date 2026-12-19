# Copyright (c) 2026, PrabaKaran1204 and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class OverheadExpenseType(Document):
	def autoname(self):
		# Same convention as Account / Warehouse: "<name> - <company abbr>", so several
		# companies can each have a "Factory Rent" type.
		abbr = frappe.get_cached_value("Company", self.company, "abbr")
		self.name = f"{self.expense_type_name.strip()} - {abbr}"

	def validate(self):
		self.validate_accounts()
		self.validate_unique_mapping()

	def validate_accounts(self):
		if self.expense_account == self.absorption_account:
			frappe.throw(_("Expense Account and Absorption Account must be different."))

		company_currency = frappe.get_cached_value("Company", self.company, "default_currency")
		accounts = frappe.get_all(
			"Account",
			filters={"name": ["in", [self.expense_account, self.absorption_account]]},
			fields=["name", "company", "is_group", "disabled", "account_type", "account_currency"],
		)
		for account in accounts:
			if account.company != self.company:
				frappe.throw(
					_("Account {0} does not belong to Company {1}.").format(
						frappe.bold(account.name), frappe.bold(self.company)
					)
				)
			if account.is_group or account.disabled:
				frappe.throw(_("Account {0} must be an enabled ledger account.").format(account.name))
			if account.account_type == "Stock":
				# Stock accounts can only be posted by stock transactions under perpetual inventory,
				# so the ACR journal could never clear them.
				frappe.throw(_("Account {0} cannot be a Stock type account.").format(account.name))
			if account.account_currency and account.account_currency != company_currency:
				frappe.throw(
					_("Account {0} must be in the company currency {1}.").format(
						account.name, company_currency
					)
				)

	def validate_unique_mapping(self):
		"""One account belongs to one expense type only, otherwise the pool is counted twice."""
		others = frappe.get_all(
			"Overhead Expense Type",
			filters={"company": self.company, "name": ["!=", self.name or ""]},
			fields=["name", "expense_account", "absorption_account"],
		)
		mine = {self.expense_account, self.absorption_account}
		for other in others:
			clash = mine & {other.expense_account, other.absorption_account}
			if clash:
				frappe.throw(
					_("Account {0} is already mapped in Overhead Expense Type {1}.").format(
						frappe.bold(clash.pop()), frappe.bold(other.name)
					),
					frappe.DuplicateEntryError,
				)


def get_expense_types(company):
	"""Expense types of a company in creation order (used by the ACR and the Stock Entry hook)."""
	return frappe.get_all(
		"Overhead Expense Type",
		filters={"company": company},
		fields=["name", "expense_type_name", "expense_account", "absorption_account"],
		order_by="creation asc, name asc",
	)
