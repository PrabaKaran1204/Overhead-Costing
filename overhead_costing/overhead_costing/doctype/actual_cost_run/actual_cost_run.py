# Copyright (c) 2026, PrabaKaran1204 and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.query_builder.functions import Max, Sum
from frappe.utils import add_days, flt, getdate

from overhead_costing.overhead_costing.costing import (
	absorption_pct,
	allocate_overhead,
	build_journal_lines,
	compute_standard_rates,
	new_unit_cost,
	overhead_per_unit,
	variance,
	variance_status,
)
from overhead_costing.overhead_costing.doctype.overhead_expense_type.overhead_expense_type import (
	get_expense_types,
)

# Production Run results re-verified at submit, compared within RESULT_TOLERANCE (stored at 9 dp).
RUN_RESULT_FIELDS = (
	"distribution_factor",
	"allocated_overhead",
	"cost_after_overhead",
	"new_unit_cost",
	"absorption_pct",
	"fg_adjustment",
)
RESULT_TOLERANCE = 1e-6


class StockEntryAlreadyCostedError(frappe.ValidationError):
	pass


class OverlappingActualCostRunError(frappe.ValidationError):
	pass


class EmptyActualCostRunError(frappe.ValidationError):
	pass


class AllocationChangedError(frappe.ValidationError):
	pass


class ActualCostRun(Document):
	# ------------------------------------------------------------------ lifecycle
	def validate(self):
		self.validate_dates()
		self.set_missing_values()
		self.validate_accounts()
		self.validate_period_overlap()
		self.validate_stock_entries_not_in_other_runs()
		self.set_totals()

	def before_submit(self):
		if not self.overhead_expenses:
			frappe.throw(_("Click Fetch Records and Run Actual Cost before submitting."))
		self.validate_records_unchanged()
		self.validate_period_not_empty()
		if not self.allocation_ok:
			frappe.throw(
				_("Total allocated overhead does not equal the overhead pool. Click Run Actual Cost."),
				title=_("Allocation Not OK"),
			)
		self.validate_allocation_unchanged()

	def on_submit(self):
		self.make_journal_entry()
		self.create_standard_rates()

	def on_cancel(self):
		self.cancel_journal_entry()
		# Rates only exist because this run was submitted. Submitted Stock Entries that used them
		# link this run through custom_standard_rate_source, and Frappe's back-link check blocks the
		# cancel in that case, so deleting here never orphans a posted standard.
		frappe.db.delete("Standard Overhead Rate", {"source_acr": self.name})

	# ------------------------------------------------------------------ buttons
	@frappe.whitelist()
	def fetch_records(self):
		"""Step 2: overhead pool per expense type + the period's production runs."""
		self.check_permission("write")
		self.ensure_draft()
		self.validate_dates()

		data = self.get_period_data()
		precision = self.precision("total_pool")

		self.set("overhead_expenses", [])
		for expense_type in data.expense_types:
			pool = flt(data.pools.get(expense_type.expense_account), precision)
			standard = flt(data.standard_by_type.get(expense_type.name), precision)
			diff = variance(standard, pool, precision)
			self.append(
				"overhead_expenses",
				{
					"expense_type": expense_type.name,
					"expense_account": expense_type.expense_account,
					"absorption_account": expense_type.absorption_account,
					"pool_amount": pool,
					"standard_absorbed": standard,
					"difference": diff,
					"status": variance_status(diff, standard),
				},
			)

		self.set("production_runs", [])
		for run in data.runs:
			self.append(
				"production_runs",
				{
					"stock_entry": run.stock_entry,
					"posting_date": run.posting_date,
					"warehouse": run.warehouse,
					"item_code": run.item_code,
					"qty": run.qty,
					"cost_before_overhead": run.cost_before_overhead,
					"standard_overhead": run.standard_overhead,
				},
			)

		self.set("run_allocations", [])
		self.save()

	@frappe.whitelist()
	def run_actual_cost(self):
		"""Step 3: formulas 1-4 and 7, read-only results."""
		self.check_permission("write")
		self.ensure_draft()
		if not self.overhead_expenses:
			frappe.throw(_("Click Fetch Records first."))

		result = self.calculate_allocation()
		self.set("run_allocations", result.run_allocations)
		for run, values in zip(self.production_runs, result.runs, strict=True):
			run.update(values)
		for expense in self.overhead_expenses:
			expense.allocated_amount = result.allocated_by_type[expense.expense_type]

		self.save()

	def calculate_allocation(self):
		"""Formulas 1-4 and 7 from the stored runs and pools. Returns the results, changes nothing.

		:return: ``_dict(run_allocations=[row dicts], runs=[values per production run, same order],
		        allocated_by_type={expense_type: amount})``
		"""
		precision = self.precision("total_pool")
		pools = {row.expense_type: flt(row.pool_amount, precision) for row in self.overhead_expenses}
		runs = [(row.stock_entry, flt(row.cost_before_overhead, precision)) for row in self.production_runs]
		factors, allocations = allocate_overhead(runs, pools, precision)
		standards = get_standard_absorbed([row.stock_entry for row in self.production_runs])

		result = frappe._dict(run_allocations=[], runs=[], allocated_by_type={})
		for run in self.production_runs:
			total = 0.0
			for expense in self.overhead_expenses:
				amount = allocations[(run.stock_entry, expense.expense_type)]
				total += amount
				result.run_allocations.append(
					{
						"stock_entry": run.stock_entry,
						"item_code": run.item_code,
						"expense_type": expense.expense_type,
						"qty": run.qty,
						"allocated_amount": amount,
						"overhead_per_unit": overhead_per_unit(amount, run.qty),
						"standard_amount": flt(standards.get((run.stock_entry, expense.expense_type))),
					}
				)

			total = flt(total, precision)
			result.runs.append(
				{
					"distribution_factor": factors[run.stock_entry] * 100,
					"allocated_overhead": total,
					"cost_after_overhead": flt(flt(run.cost_before_overhead) + total, precision),
					"new_unit_cost": new_unit_cost(run.cost_before_overhead, total, run.qty),
					"absorption_pct": absorption_pct(total, run.standard_overhead),
					"fg_adjustment": flt(total - flt(run.standard_overhead), precision),
				}
			)

		for expense in self.overhead_expenses:
			result.allocated_by_type[expense.expense_type] = flt(
				sum(allocations[(run.stock_entry, expense.expense_type)] for run in self.production_runs),
				precision,
			)
		return result

	def ensure_draft(self):
		if self.docstatus != 0:
			frappe.throw(_("Only a draft Actual Cost Run can be recalculated."))

	# ------------------------------------------------------------------ validations
	def validate_dates(self):
		if self.from_date and self.to_date and getdate(self.from_date) > getdate(self.to_date):
			frappe.throw(_("From Date cannot be after To Date."))

	def set_missing_values(self):
		if not self.cost_center:
			self.cost_center = frappe.get_cached_value("Company", self.company, "cost_center")

		if not self.fg_adjustment_account:
			self.fg_adjustment_account = frappe.db.get_value(
				"Actual Cost Run",
				{"company": self.company, "docstatus": 1},
				"fg_adjustment_account",
				order_by="to_date desc",
			)

	def validate_accounts(self):
		if not self.fg_adjustment_account:
			return  # reported by Frappe's mandatory check

		account = frappe.db.get_value(
			"Account",
			self.fg_adjustment_account,
			["company", "is_group", "root_type", "account_type"],
			as_dict=True,
		)
		if not account or account.company != self.company:
			frappe.throw(
				_("Account {0} does not belong to Company {1}.").format(
					self.fg_adjustment_account, self.company
				)
			)
		if account.is_group or account.root_type != "Asset" or account.account_type == "Stock":
			frappe.throw(
				_(
					"Finished Goods Overhead Adjustment Account must be an Asset ledger that is not of "
					"type Stock (a Journal Entry cannot post to Stock accounts under perpetual inventory)."
				)
			)

		if self.cost_center and frappe.get_cached_value("Cost Center", self.cost_center, "company") != (
			self.company
		):
			frappe.throw(
				_("Cost Center {0} does not belong to Company {1}.").format(self.cost_center, self.company)
			)

	def validate_period_overlap(self):
		overlapping = frappe.get_all(
			"Actual Cost Run",
			filters={
				"company": self.company,
				"docstatus": 1,
				"name": ["!=", self.name or ""],
				"from_date": ["<=", self.to_date],
				"to_date": [">=", self.from_date],
			},
			pluck="name",
			limit=1,
		)
		if overlapping:
			frappe.throw(
				_("The period overlaps with submitted Actual Cost Run {0}.").format(
					frappe.bold(overlapping[0])
				),
				OverlappingActualCostRunError,
				title=_("Overlapping Period"),
			)

	def validate_stock_entries_not_in_other_runs(self):
		stock_entries = [row.stock_entry for row in self.production_runs if row.stock_entry]
		if not stock_entries:
			return

		run = frappe.qb.DocType("ACR Production Run")
		acr = frappe.qb.DocType("Actual Cost Run")
		duplicates = (
			frappe.qb.from_(run)
			.join(acr)
			.on(run.parent == acr.name)
			.select(run.stock_entry, acr.name)
			.where(
				(acr.docstatus == 1)
				& (acr.name != (self.name or ""))
				& (run.parenttype == "Actual Cost Run")
				& (run.stock_entry.isin(stock_entries))
			)
			.limit(1)
			.run(as_dict=True)
		)
		if duplicates:
			frappe.throw(
				_("Stock Entry {0} is already included in submitted Actual Cost Run {1}.").format(
					frappe.bold(duplicates[0].stock_entry), frappe.bold(duplicates[0].name)
				),
				StockEntryAlreadyCostedError,
				title=_("Double Inclusion"),
			)

	def validate_records_unchanged(self):
		"""The ledger may have moved between Fetch Records and Submit; never post a stale snapshot."""
		precision = self.precision("total_pool")
		data = self.get_period_data()

		current = {
			"runs": {r.stock_entry: flt(r.cost_before_overhead, precision) for r in data.runs},
			"pools": {t.name: flt(data.pools.get(t.expense_account), precision) for t in data.expense_types},
			"standards": {
				t.name: flt(data.standard_by_type.get(t.name), precision) for t in data.expense_types
			},
		}
		stored = {
			"runs": {r.stock_entry: flt(r.cost_before_overhead, precision) for r in self.production_runs},
			"pools": {r.expense_type: flt(r.pool_amount, precision) for r in self.overhead_expenses},
			"standards": {
				r.expense_type: flt(r.standard_absorbed, precision) for r in self.overhead_expenses
			},
		}
		if current != stored:
			frappe.throw(
				_(
					"Stock Entries or overhead postings in this period changed after Fetch Records. "
					"Click Fetch Records and Run Actual Cost again."
				),
				title=_("Records Changed"),
			)

	def validate_period_not_empty(self):
		"""A run with no production and no overhead posts nothing and creates no rates, yet as a submitted
		run it would close the period for good (overlap check, backdating block). Refuse it."""
		if self.production_runs or any(flt(r.pool_amount) for r in self.overhead_expenses):
			return
		frappe.throw(
			_(
				"There are no submitted Manufacture Stock Entries and no overhead postings between {0} and "
				"{1}, so there is nothing to cost. Check the dates, or delete this draft. Submitting it would "
				"close the period for later Actual Cost Runs."
			).format(
				frappe.bold(frappe.format(self.from_date, "Date")),
				frappe.bold(frappe.format(self.to_date, "Date")),
			),
			EmptyActualCostRunError,
			title=_("Nothing to Cost"),
		)

	def validate_allocation_unchanged(self):
		"""Allocations feed the Journal Entry check and the standard rates, so recompute them from the
		(already re-verified) runs and pools and refuse a draft whose stored results were edited.
		Refusing rather than silently overwriting keeps what is posted equal to what the user reviewed."""
		precision = self.precision("total_pool")
		money_tolerance = 0.5 / (10 ** (precision or 2))
		result = self.calculate_allocation()

		def same(expected, stored, fields, tolerance):
			return all(abs(flt(expected.get(f)) - flt(stored.get(f))) <= tolerance for f in fields)

		expected_rows = {(r["stock_entry"], r["expense_type"]): r for r in result.run_allocations}
		stored_rows = {(r.stock_entry, r.expense_type): r for r in self.run_allocations}
		unchanged = (
			expected_rows.keys() == stored_rows.keys()
			and len(stored_rows) == len(self.run_allocations)
			and all(
				stored_rows[key].item_code == row["item_code"]
				and same(row, stored_rows[key], ("allocated_amount", "standard_amount"), money_tolerance)
				and same(row, stored_rows[key], ("qty", "overhead_per_unit"), RESULT_TOLERANCE)
				for key, row in expected_rows.items()
			)
			and all(
				same(values, run, RUN_RESULT_FIELDS, RESULT_TOLERANCE)
				for values, run in zip(result.runs, self.production_runs, strict=True)
			)
			and all(
				abs(flt(result.allocated_by_type.get(r.expense_type)) - flt(r.allocated_amount))
				<= money_tolerance
				for r in self.overhead_expenses
			)
		)
		if not unchanged:
			frappe.throw(
				_(
					"The allocation results do not match a fresh calculation from the fetched records. "
					"Click Run Actual Cost again before submitting."
				),
				AllocationChangedError,
				title=_("Allocation Changed"),
			)

	def set_totals(self):
		precision = self.precision("total_pool")
		self.total_pool = flt(sum(flt(r.pool_amount) for r in self.overhead_expenses), precision)
		self.total_standard = flt(sum(flt(r.standard_absorbed) for r in self.overhead_expenses), precision)
		self.total_difference = flt(self.total_standard - self.total_pool, precision)
		self.total_cost_before_overhead = flt(
			sum(flt(r.cost_before_overhead) for r in self.production_runs), precision
		)
		self.total_allocated = flt(sum(flt(r.allocated_overhead) for r in self.production_runs), precision)
		self.total_cost_after_overhead = flt(
			self.total_cost_before_overhead + self.total_allocated, precision
		)

		allocated_by_type = {}
		for row in self.run_allocations:
			allocated_by_type[row.expense_type] = allocated_by_type.get(row.expense_type, 0) + flt(
				row.allocated_amount
			)

		tolerance = 0.5 / (10 ** (precision or 2))
		computed = bool(self.run_allocations) or not self.production_runs
		self.allocation_ok = int(
			bool(self.overhead_expenses)
			and computed
			and all(
				abs(flt(allocated_by_type.get(r.expense_type)) - flt(r.pool_amount)) < tolerance
				for r in self.overhead_expenses
			)
			and abs(self.total_allocated - self.total_pool) < tolerance
		)

	# ------------------------------------------------------------------ data collection
	def get_period_data(self):
		expense_types = get_expense_types(self.company)
		if not expense_types:
			frappe.throw(_("Create Overhead Expense Types for Company {0} first.").format(self.company))

		runs = get_production_runs(self.company, self.from_date, self.to_date, self.precision("total_pool"))
		standards = get_standard_absorbed([run.stock_entry for run in runs])

		standard_by_type = {}
		for (_stock_entry, expense_type), amount in standards.items():
			standard_by_type[expense_type] = standard_by_type.get(expense_type, 0) + amount

		return frappe._dict(
			expense_types=expense_types,
			pools=get_overhead_pool(
				self.company, self.from_date, self.to_date, [t.expense_account for t in expense_types]
			),
			runs=runs,
			standard_by_type=standard_by_type,
		)

	# ------------------------------------------------------------------ postings
	def make_journal_entry(self):
		precision = self.precision("total_pool")
		lines = build_journal_lines(
			[
				{
					"expense_type": row.expense_type,
					"expense_account": row.expense_account,
					"absorption_account": row.absorption_account,
					"pool_amount": row.pool_amount,
					"standard_absorbed": row.standard_absorbed,
				}
				for row in self.overhead_expenses
			],
			self.fg_adjustment_account,
			precision,
		)
		if not lines:
			frappe.msgprint(_("Overhead pool and standard absorbed are both zero; no Journal Entry posted."))
			return

		je = frappe.new_doc("Journal Entry")
		je.update(
			{
				"voucher_type": "Journal Entry",
				"company": self.company,
				"posting_date": self.to_date,
				"title": _("Actual Cost Run {0}").format(self.name),
				"user_remark": _(
					"Overhead absorption and true-up for Actual Cost Run {0} ({1} to {2})"
				).format(self.name, self.from_date, self.to_date),
			}
		)
		for line in lines:
			je.append(
				"accounts",
				{
					"account": line["account"],
					"debit_in_account_currency": line["debit"],
					"credit_in_account_currency": line["credit"],
					"cost_center": self.cost_center,
					"user_remark": line["remark"],
				},
			)

		# System-generated posting of a run whose submit permission Frappe already checked;
		# the submitter may not hold Journal Entry rights of their own.
		je.flags.ignore_permissions = True
		je.insert()
		je.submit()
		self.db_set("journal_entry", je.name)

	def cancel_journal_entry(self):
		if not self.journal_entry:
			return
		je = frappe.get_doc("Journal Entry", self.journal_entry)
		if je.docstatus == 1:
			# reversal of the system-generated entry above, see make_journal_entry
			je.flags.ignore_permissions = True
			je.cancel()

	def create_standard_rates(self):
		rates = compute_standard_rates(
			(row.item_code, row.expense_type, row.overhead_per_unit) for row in self.run_allocations
		)
		valid_from = add_days(self.to_date, 1)
		for (item_code, expense_type), rate in rates.items():
			# Rates are system records derived from this submitted run (users have read-only access).
			frappe.get_doc(
				{
					"doctype": "Standard Overhead Rate",
					"company": self.company,
					"item_code": item_code,
					"expense_type": expense_type,
					"rate": rate,
					"valid_from": valid_from,
					"source_acr": self.name,
				}
			).insert(ignore_permissions=True)


# ---------------------------------------------------------------------- queries
def get_overhead_pool(company, from_date, to_date, accounts):
	"""Debit - Credit per mapped expense account in one grouped query.

	Excludes Period Closing Vouchers (they zero P&L, not overhead) and the journals posted by any
	Actual Cost Run, which clear the pool and must never be counted as overhead themselves.
	"""
	if not accounts:
		return {}

	gle = frappe.qb.DocType("GL Entry")
	acr = frappe.qb.DocType("Actual Cost Run")
	acr_journals = (
		frappe.qb.from_(acr)
		.select(acr.journal_entry)
		.where(acr.journal_entry.isnotnull() & (acr.journal_entry != ""))
	)
	rows = (
		frappe.qb.from_(gle)
		.select(gle.account, Sum(gle.debit - gle.credit).as_("amount"))
		.where(
			(gle.company == company)
			& (gle.is_cancelled == 0)
			& (gle.posting_date >= from_date)
			& (gle.posting_date <= to_date)
			& (gle.account.isin(accounts))
			& (gle.voucher_type != "Period Closing Voucher")
			& (gle.voucher_no.notin(acr_journals))
		)
		.groupby(gle.account)
		.run(as_dict=True)
	)
	return {row.account: flt(row.amount) for row in rows}


def get_production_runs(company, from_date, to_date, precision=2):
	"""Submitted Manufacture Stock Entries of the period, one row per entry (one finished item)."""
	se = frappe.qb.DocType("Stock Entry")
	sed = frappe.qb.DocType("Stock Entry Detail")
	rows = (
		frappe.qb.from_(se)
		.join(sed)
		.on((sed.parent == se.name) & (sed.parenttype == "Stock Entry"))
		.select(
			se.name.as_("stock_entry"),
			se.posting_date,
			se.custom_total_standard_overhead.as_("standard_overhead"),
			Max(sed.item_code).as_("item_code"),
			Max(sed.t_warehouse).as_("warehouse"),
			Sum(sed.transfer_qty).as_("qty"),
			Sum(sed.amount).as_("fg_amount"),
		)
		.where(
			(se.company == company)
			& (se.docstatus == 1)
			& (se.purpose == "Manufacture")
			& (se.posting_date >= from_date)
			& (se.posting_date <= to_date)
			& (sed.is_finished_item == 1)
		)
		.groupby(se.name, se.posting_date, se.posting_time, se.custom_total_standard_overhead)
		.orderby(se.posting_date)
		.orderby(se.posting_time)
		.orderby(se.name)
		.run(as_dict=True)
	)
	for row in rows:
		row.standard_overhead = flt(row.standard_overhead, precision)
		# finished-good value without the standard overhead the entry already carries
		row.cost_before_overhead = flt(flt(row.fg_amount) - row.standard_overhead, precision)
	return rows


def get_standard_absorbed(stock_entries):
	"""``{(stock_entry, expense_type): standard amount}`` from the entries' allocation tables."""
	if not stock_entries:
		return {}

	sca = frappe.qb.DocType("Standard Cost Allocation")
	rows = (
		frappe.qb.from_(sca)
		.select(sca.parent, sca.expense_type, Sum(sca.amount).as_("amount"))
		.where(
			(sca.parenttype == "Stock Entry")
			& (sca.parentfield == "custom_standard_cost_allocation")
			& (sca.parent.isin(stock_entries))
		)
		.groupby(sca.parent, sca.expense_type)
		.run(as_dict=True)
	)
	return {(row.parent, row.expense_type): flt(row.amount) for row in rows}
