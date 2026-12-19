"""Pure costing arithmetic for the Actual Cost Run.

Nothing in this module reads or writes the database, so every formula of the
specification (section 3.3) can be unit-tested in isolation and the controllers
stay thin.

Rounding rule (applies everywhere money is allocated):
    1. compute every share at full precision;
    2. round each share to the currency precision;
    3. add the per-expense-type residue (pool - sum of rounded shares) to the run
       that received the largest share of that type (first such run on a tie).
    The rounded shares of a type therefore always add up to the pool exactly.
    Rates (overhead per unit, standard rate) are stored unrounded (9 decimals).
"""

import frappe
from frappe import _
from frappe.utils import flt

RATE_PRECISION = 9


class ZeroAllocationBaseError(frappe.ValidationError):
	pass


def allocate_overhead(runs, pools, precision=2):
	"""Formulas 1 and 2.

	:param runs: list of ``(run_key, cost_before_overhead)`` in display order.
	:param pools: ``{expense_type: pool_amount}``.
	:param precision: currency precision used to round each allocated amount.
	:return: ``(factors, allocations)`` where ``factors = {run_key: fraction}``
	        and ``allocations = {(run_key, expense_type): amount}``.
	"""
	for key, cost in runs:
		if flt(cost) < 0:
			frappe.throw(
				_("Run {0} has a negative cost before overhead ({1}).").format(key, cost),
				title=_("Invalid Production Run"),
			)

	total_base = sum(flt(cost) for _key, cost in runs)
	total_pool = sum(abs(flt(amount)) for amount in pools.values())

	if not total_base:
		if total_pool:
			frappe.throw(
				_(
					"The overhead pool is not zero but the total cost before overhead of the period is zero, "
					"so there is no base to distribute it on. Check the period's Manufacture Stock Entries."
				),
				exc=ZeroAllocationBaseError,
				title=_("Nothing to Allocate To"),
			)
		return {key: 0.0 for key, _cost in runs}, {(key, t): 0.0 for key, _c in runs for t in pools}

	factors = {key: flt(cost) / total_base for key, cost in runs}

	allocations = {}
	for expense_type, pool in pools.items():
		pool = flt(pool, precision)
		raw = {key: factors[key] * pool for key, _cost in runs}
		rounded = {key: flt(value, precision) for key, value in raw.items()}

		residue = flt(pool - sum(rounded.values()), precision)
		if residue:
			# largest absolute share absorbs the rounding residue; max() keeps the first on ties
			target = max(raw, key=lambda k: abs(raw[k]))
			rounded[target] = flt(rounded[target] + residue, precision)

		for key, amount in rounded.items():
			allocations[(key, expense_type)] = amount

	return factors, allocations


def new_unit_cost(cost_before_overhead, allocated_overhead, qty):
	"""Formula 3: cost before overhead per unit + allocated overhead per unit."""
	if not flt(qty):
		return 0.0
	return (flt(cost_before_overhead) + flt(allocated_overhead)) / flt(qty)


def overhead_per_unit(allocated_amount, qty):
	"""Formula 4, kept unrounded (stored with RATE_PRECISION)."""
	if not flt(qty):
		return 0.0
	return flt(flt(allocated_amount) / flt(qty), RATE_PRECISION)


def compute_standard_rates(per_unit_rows):
	"""Formula 5: simple average of overhead per unit per (item, expense type).

	:param per_unit_rows: iterable of ``(item_code, expense_type, overhead_per_unit)``,
	        one entry per run and expense type of the reference ACR.
	:return: ``{(item_code, expense_type): rate}``
	"""
	buckets = {}
	for item_code, expense_type, per_unit in per_unit_rows:
		buckets.setdefault((item_code, expense_type), []).append(flt(per_unit))

	return {key: flt(sum(values) / len(values), RATE_PRECISION) for key, values in buckets.items()}


def standard_amount(rate, qty, precision=2):
	"""Formula 6: standard rate x quantity produced, rounded to currency precision."""
	return flt(flt(rate) * flt(qty), precision)


def absorption_pct(actual_allocated, standard_absorbed):
	"""Formula 7 as a percentage. ``None`` when no standard was absorbed (undefined)."""
	if not flt(standard_absorbed):
		return None
	return (flt(actual_allocated) / flt(standard_absorbed) - 1) * 100


def variance(standard_absorbed, actual, precision=2):
	"""Formula 8: standard - actual. Positive = over-absorbed, negative = under-absorbed."""
	return flt(flt(standard_absorbed) - flt(actual), precision)


def variance_status(diff, standard_absorbed=None):
	"""Label of a variance row. "No Standard" when nothing was absorbed at standard (Month 1, or items
	without a standard rate yet): the whole pool is then the first allocation, not an under-absorption."""
	if standard_absorbed is not None and not flt(standard_absorbed):
		return "No Standard"
	if diff > 0:
		return "Over-absorbed"
	if diff < 0:
		return "Under-absorbed"
	return "Nil"


def build_journal_lines(expenses, fg_adjustment_account, precision=2):
	"""Journal Entry lines for the ACR, per expense type (section 3.4).

	One formula covers both the Month 1 posting (no standard) and the true-up:
	    Dr "- Absorption"          standard absorbed
	    Cr expense account         actual pool
	    Dr/Cr FG adjustment        actual - standard (Dr if positive, Cr if negative)

	:param expenses: iterable of dicts with ``expense_type, expense_account,
	        absorption_account, pool_amount, standard_absorbed``.
	The Finished Goods side is gathered into at most one debit line (types with actual > standard)
	and one credit line (types with actual < standard), as laid out in section 3.4 and the worked
	example (FG 360 Dr / 80 Cr); the per-type split stays visible in the ACR variance table.

	:return: list of dicts ``{account, debit, credit, remark}``; zero lines are skipped.
	"""
	lines = []

	def add(account, amount, remark):
		amount = flt(amount, precision)
		if not amount:
			return
		lines.append(
			{
				"account": account,
				"debit": amount if amount > 0 else 0.0,
				"credit": -amount if amount < 0 else 0.0,
				"remark": remark,
			}
		)

	fg_debit = fg_credit = 0.0
	for row in expenses:
		standard = flt(row["standard_absorbed"], precision)
		actual = flt(row["pool_amount"], precision)
		add(row["absorption_account"], standard, row["expense_type"])
		add(row["expense_account"], -actual, row["expense_type"])

		diff = flt(actual - standard, precision)
		if diff > 0:
			fg_debit += diff
		else:
			fg_credit += -diff

	add(fg_adjustment_account, fg_debit, "Actual overhead above standard")
	add(fg_adjustment_account, -fg_credit, "Standard overhead above actual")
	return lines
