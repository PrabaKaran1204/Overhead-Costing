# Copyright (c) 2026, PrabaKaran1204 and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe.query_builder.functions import Max


class StandardOverheadRate(Document):
	pass


def on_doctype_update():
	# lookup pattern: company + item, latest valid_from <= posting date
	frappe.db.add_index("Standard Overhead Rate", ["company", "item_code", "valid_from"])


def get_standard_rates(company, item_code, posting_date):
	"""Rates of the latest Actual Cost Run that produced this item and is valid on ``posting_date``.

	:return: ``({expense_type: rate}, source_acr)`` or ``({}, None)`` when no standard exists yet.
	"""
	sor = frappe.qb.DocType("Standard Overhead Rate")
	latest = (
		frappe.qb.from_(sor)
		.select(Max(sor.valid_from))
		.where((sor.company == company) & (sor.item_code == item_code) & (sor.valid_from <= posting_date))
	)
	rows = (
		frappe.qb.from_(sor)
		.select(sor.expense_type, sor.rate, sor.source_acr)
		.where((sor.company == company) & (sor.item_code == item_code) & (sor.valid_from == latest))
		.run(as_dict=True)
	)
	if not rows:
		return {}, None

	return {row.expense_type: row.rate for row in rows}, rows[0].source_acr
