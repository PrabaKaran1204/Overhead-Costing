"""Standard overhead on Manufacture Stock Entries (Part 3), wired through doc_events.

How the posting happens without touching ERPNext:
each standard amount is added as an ``additional_costs`` row whose expense account is the
"- Absorption" account. ERPNext's own Stock Entry logic then

* adds it to the finished item's valuation (``distribute_additional_costs`` /
  ``update_valuation_rate``), so the stock ledger and the Finished Goods stock account
  are debited with the standard overhead, and
* credits the absorption account in ``get_gl_entries``.

Cancelling the Stock Entry reverses both through the normal stock/GL reversal.
The hook runs in ``before_validate`` because ``calculate_rate_and_amount`` runs inside
the controller's ``validate``.
"""

import frappe
from frappe import _
from frappe.utils import flt, nowdate

from overhead_costing.overhead_costing.costing import standard_amount
from overhead_costing.overhead_costing.doctype.overhead_expense_type.overhead_expense_type import (
	get_expense_types,
)
from overhead_costing.overhead_costing.doctype.standard_overhead_rate.standard_overhead_rate import (
	get_standard_rates,
)

NO_STANDARD_ONLOAD_KEY = "overhead_costing_no_standard_item"


def apply_standard_overhead(doc, method=None):
	if doc.purpose != "Manufacture" or doc.docstatus == 2 or doc.get("is_return"):
		return

	expense_types = get_expense_types(doc.company)
	absorption_accounts = {t.absorption_account for t in expense_types}

	# Rebuild from scratch on every save/submit: drop rows this hook added earlier and leave
	# any other additional cost (freight, job work, ...) untouched.
	for row in [r for r in doc.get("additional_costs") if r.expense_account in absorption_accounts]:
		doc.remove(row)
	for idx, row in enumerate(doc.get("additional_costs"), start=1):
		row.idx = idx

	doc.set("custom_standard_cost_allocation", [])
	doc.custom_total_standard_overhead = 0
	doc.custom_standard_rate_source = None
	doc.set_onload(NO_STANDARD_ONLOAD_KEY, None)

	if not expense_types:
		return

	item_code, qty = get_finished_good(doc)
	if not item_code or qty <= 0:
		return

	rates, source_acr = get_standard_rates(doc.company, item_code, get_effective_posting_date(doc))
	if not rates:
		# Production is not blocked (design note section 4). The toast confirms the save; the form
		# keeps a persistent warning through __onload (public/js/stock_entry.js), since a toast
		# disappears after a few seconds and the empty allocation table sits on another tab.
		doc.set_onload(NO_STANDARD_ONLOAD_KEY, item_code)
		frappe.msgprint(
			_(
				"No standard overhead rate exists yet for {0}. The entry is valued without overhead; "
				"the next Actual Cost Run will allocate its actual overhead."
			).format(frappe.bold(item_code)),
			indicator="orange",
			alert=True,
		)
		return
	precision = doc.precision("total_additional_costs") or 2
	total = 0.0
	for expense_type in expense_types:
		if expense_type.name not in rates:
			continue

		rate = flt(rates[expense_type.name])
		amount = standard_amount(rate, qty, precision)
		total += amount
		doc.append(
			"custom_standard_cost_allocation",
			{
				"expense_type": expense_type.name,
				"absorption_account": expense_type.absorption_account,
				"rate": rate,
				"qty": qty,
				"amount": amount,
			},
		)
		if amount:
			doc.append(
				"additional_costs",
				{
					"expense_account": expense_type.absorption_account,
					"description": _("Standard overhead - {0}").format(expense_type.expense_type_name),
					"amount": amount,
					"exchange_rate": 1,
					"base_amount": amount,
				},
			)

	doc.custom_total_standard_overhead = flt(total, precision)
	doc.custom_standard_rate_source = source_acr


def set_no_standard_onload(doc, method=None):
	"""``onload``: flag a Manufacture entry that carries no standard overhead for its finished good, so
	the form can show why its Standard Cost Allocation table is empty."""
	if doc.purpose != "Manufacture" or doc.docstatus == 2 or doc.get("is_return"):
		return
	if doc.get("custom_standard_cost_allocation") or not get_expense_types(doc.company):
		return
	item_code, qty = get_finished_good(doc)
	if item_code and qty > 0:
		doc.set_onload(NO_STANDARD_ONLOAD_KEY, item_code)


def validate_period_not_costed(doc, method=None):
	"""A Manufacture entry dated inside a submitted Actual Cost Run period would never be costed:
	that run is closed and the next one starts after it, so its overhead could not be trued up."""
	if doc.purpose != "Manufacture" or doc.get("is_return"):
		return

	costed_by = frappe.get_all(
		"Actual Cost Run",
		filters={
			"company": doc.company,
			"docstatus": 1,
			"from_date": ["<=", doc.posting_date],
			"to_date": [">=", doc.posting_date],
		},
		pluck="name",
		limit=1,
	)
	if costed_by:
		frappe.throw(
			_(
				"Posting Date {0} falls in the period of submitted Actual Cost Run {1}. Post the entry in "
				"an open period, or cancel that Actual Cost Run first."
			).format(frappe.bold(frappe.format(doc.posting_date, "Date")), frappe.bold(costed_by[0])),
			title=_("Period Already Costed"),
		)


def get_finished_good(doc):
	"""(item_code, stock qty) of the finished good.

	``is_finished_item`` is normally already set (Work Order / BOM flows, the form, our demo).
	For an independent entry it is resolved the way ERPNext does later in ``validate``.
	"""
	rows = [d for d in doc.get("items") if d.is_finished_item and d.t_warehouse]
	if not rows:
		finished_item = doc.get_finished_item()
		rows = [
			d
			for d in doc.get("items")
			if finished_item and d.item_code == finished_item and d.t_warehouse and not d.s_warehouse
		]
	if not rows:
		return None, 0

	item_code = rows[0].item_code
	qty = sum(flt(d.qty) * flt(d.conversion_factor or 1) for d in rows if d.item_code == item_code)
	return item_code, qty


def get_effective_posting_date(doc):
	# ERPNext resets the posting date to today in validate unless "Edit Posting Date" is set;
	# use the same date here so the rate matches the date the entry is posted on.
	if doc.get("set_posting_time") or frappe.flags.in_import:
		return doc.posting_date or nowdate()
	return nowdate()
