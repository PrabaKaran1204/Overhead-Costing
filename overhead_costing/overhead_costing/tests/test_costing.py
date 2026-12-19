"""Unit tests of the pure costing formulas (no database writes).

Covers the section 4 worked example, rounding, both variance directions and the
zero-cost / zero-pool edge cases.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from overhead_costing.overhead_costing.costing import (
	ZeroAllocationBaseError,
	absorption_pct,
	allocate_overhead,
	build_journal_lines,
	compute_standard_rates,
	new_unit_cost,
	overhead_per_unit,
	standard_amount,
	variance,
	variance_status,
)
from overhead_costing.setup.demo import MONTH1_RUNS, OVERHEAD_POOL

FG = "FG Adjustment"


# section 4 worked example: (run, item, qty, cost before overhead) and the Month 1 pool
M1_RUNS = (
	("M1-1", "Product A", 100, 60000),
	("M1-2", "Product B", 50, 40000),
	("M1-3", "Product A", 200, 100000),
)
M1_POOL = {"Utilities": 1000, "Rent": 3000}


class TestWorkedExample(FrappeTestCase):
	"""Section 4 of the specification, number by number."""

	def month1(self):
		factors, alloc = allocate_overhead([(r[0], r[3]) for r in M1_RUNS], M1_POOL)
		return factors, alloc

	def test_month1_allocation(self):
		factors, alloc = self.month1()
		self.assertEqual(
			{k: round(v, 6) for k, v in factors.items()}, {"M1-1": 0.3, "M1-2": 0.2, "M1-3": 0.5}
		)

		expected = {
			"M1-1": (300, 900, 1200, 612.00, 3.00, 9.00),
			"M1-2": (200, 600, 800, 816.00, 4.00, 12.00),
			"M1-3": (500, 1500, 2000, 510.00, 2.50, 7.50),
		}
		for run, _item, qty, cost in M1_RUNS:
			utilities, rent = alloc[(run, "Utilities")], alloc[(run, "Rent")]
			e = expected[run]
			self.assertEqual((utilities, rent, utilities + rent), e[:3])
			self.assertAlmostEqual(new_unit_cost(cost, utilities + rent, qty), e[3], places=6)
			self.assertAlmostEqual(overhead_per_unit(utilities, qty), e[4], places=9)
			self.assertAlmostEqual(overhead_per_unit(rent, qty), e[5], places=9)

	def standard_rates(self):
		_factors, alloc = self.month1()
		rows = []
		for run, item, qty, _cost in M1_RUNS:
			for expense_type in M1_POOL:
				rows.append((item, expense_type, overhead_per_unit(alloc[(run, expense_type)], qty)))
		return compute_standard_rates(rows)

	def test_standard_rates_formula_5(self):
		rates = self.standard_rates()
		self.assertEqual(rates[("Product A", "Utilities")], 2.75)
		self.assertEqual(rates[("Product A", "Rent")], 8.25)
		self.assertEqual(rates[("Product B", "Utilities")], 4.0)
		self.assertEqual(rates[("Product B", "Rent")], 12.0)

	def test_month2_true_up(self):
		rates = self.standard_rates()
		m2_runs = [("M2-1", "Product A", 80, 48000), ("M2-2", "Product B", 40, 32000)]

		# formula 6: standard on each new Stock Entry
		standard = {
			(run, t): standard_amount(rates[(item, t)], qty)
			for run, item, qty, _c in m2_runs
			for t in M1_POOL
		}
		self.assertEqual(
			standard,
			{
				("M2-1", "Utilities"): 220,
				("M2-1", "Rent"): 660,
				("M2-2", "Utilities"): 160,
				("M2-2", "Rent"): 480,
			},
		)
		std_total = {run: standard[(run, "Utilities")] + standard[(run, "Rent")] for run, *_ in m2_runs}
		self.assertEqual(std_total, {"M2-1": 880, "M2-2": 640})

		# base is cost before overhead (standard excluded) -> 60% / 40%
		m2_pool = {"Utilities": 300, "Rent": 1500}
		factors, alloc = allocate_overhead([(r[0], r[3]) for r in m2_runs], m2_pool)
		self.assertAlmostEqual(factors["M2-1"], 0.6)
		self.assertAlmostEqual(factors["M2-2"], 0.4)
		self.assertEqual((alloc[("M2-1", "Utilities")], alloc[("M2-1", "Rent")]), (180, 900))
		self.assertEqual((alloc[("M2-2", "Utilities")], alloc[("M2-2", "Rent")]), (120, 600))

		# formula 7
		self.assertAlmostEqual(absorption_pct(1080, 880), 22.727, places=3)
		self.assertAlmostEqual(absorption_pct(720, 640), 12.5, places=6)

		# formula 8: variance table, both directions
		std_by_type = {t: standard[("M2-1", t)] + standard[("M2-2", t)] for t in m2_pool}
		self.assertEqual(std_by_type, {"Utilities": 380, "Rent": 1140})
		self.assertEqual(variance(380, 300), 80)
		self.assertEqual(variance_status(variance(380, 300)), "Over-absorbed")
		self.assertEqual(variance(1140, 1500), -360)
		self.assertEqual(variance_status(variance(1140, 1500)), "Under-absorbed")

		# true-up Journal Entry
		lines = build_journal_lines(
			[
				{
					"expense_type": t,
					"expense_account": t,
					"absorption_account": f"{t} - Absorption",
					"pool_amount": m2_pool[t],
					"standard_absorbed": std_by_type[t],
				}
				for t in m2_pool
			],
			FG,
		)
		by_account = {(line["account"], line["debit"], line["credit"]) for line in lines}
		self.assertEqual(
			by_account,
			{
				("Utilities", 0, 300),
				("Rent", 0, 1500),
				("Utilities - Absorption", 380, 0),
				("Rent - Absorption", 1140, 0),
				(FG, 360, 0),
				(FG, 0, 80),
			},
		)
		self.assertEqual(sum(line["debit"] for line in lines), 1880)
		self.assertEqual(sum(line["credit"] for line in lines), 1880)

		# net FG increase 280 = each run's actual minus standard (200 + 80)
		self.assertEqual(1080 - 880, 200)
		self.assertEqual(720 - 640, 80)
		fg_net = sum(line["debit"] - line["credit"] for line in lines if line["account"] == FG)
		self.assertEqual(fg_net, 280)


class TestAllocationRules(FrappeTestCase):
	def test_rounding_residue_goes_to_largest_share(self):
		_f, alloc = allocate_overhead([("a", 1), ("b", 1), ("c", 1)], {"Rent": 100})
		amounts = [alloc[(k, "Rent")] for k in "abc"]
		self.assertEqual(amounts, [33.34, 33.33, 33.33])
		self.assertEqual(flt(sum(amounts), 2), 100)

		_f, alloc = allocate_overhead([("small", 1), ("big", 2)], {"Rent": 0.01})
		self.assertEqual((alloc[("small", "Rent")], alloc[("big", "Rent")]), (0.0, 0.01))

	def test_allocation_sums_to_pool_for_sample_data(self):
		runs = [(run, cost) for run, _wh, _item, _qty, cost in MONTH1_RUNS]
		_f, alloc = allocate_overhead(runs, OVERHEAD_POOL)
		for expense_type, pool in OVERHEAD_POOL.items():
			self.assertEqual(flt(sum(alloc[(run, expense_type)] for run, _c in runs), 2), pool)
		self.assertEqual(flt(sum(alloc.values()), 2), 320000)

	def test_negative_pool_is_allocated(self):
		# a net credit on an expense account (e.g. a refund) is allocated and reverses value
		_f, alloc = allocate_overhead([("a", 1), ("b", 2)], {"Rent": -90})
		self.assertEqual((alloc[("a", "Rent")], alloc[("b", "Rent")]), (-30, -60))

	def test_zero_cost_run_gets_no_overhead(self):
		factors, alloc = allocate_overhead([("free", 0), ("paid", 500)], {"Rent": 100})
		self.assertEqual(factors["free"], 0)
		self.assertEqual(alloc[("free", "Rent")], 0)
		self.assertEqual(alloc[("paid", "Rent")], 100)

	def test_zero_pool_allocates_zero(self):
		_f, alloc = allocate_overhead([("a", 10), ("b", 20)], {"Rent": 0, "Power": 0})
		self.assertTrue(all(v == 0 for v in alloc.values()))
		self.assertEqual(build_journal_lines([], FG), [])

	def test_pool_without_base_throws(self):
		with self.assertRaises(ZeroAllocationBaseError):
			allocate_overhead([("free", 0)], {"Rent": 100})
		with self.assertRaises(ZeroAllocationBaseError):
			allocate_overhead([], {"Rent": 100})
		# nothing to allocate and nothing to allocate to is fine
		self.assertEqual(allocate_overhead([], {"Rent": 0}), ({}, {}))

	def test_variance_status_without_standard(self):
		self.assertEqual(variance_status(variance(0, 1500), 0), "No Standard")
		self.assertEqual(variance_status(variance(0, 0), 0), "No Standard")
		self.assertEqual(variance_status(variance(1140, 1500), 1140), "Under-absorbed")
		self.assertEqual(variance_status(variance(380, 300), 380), "Over-absorbed")
		self.assertEqual(variance_status(variance(300, 300), 300), "Nil")

	def test_negative_cost_throws(self):
		with self.assertRaisesRegex(frappe.ValidationError, "negative cost before overhead"):
			allocate_overhead([("bad", -1), ("ok", 10)], {"Rent": 100})

	def test_month1_journal_has_single_finished_goods_debit(self):
		lines = build_journal_lines(
			[
				{
					"expense_type": t,
					"expense_account": t,
					"absorption_account": f"{t} - Absorption",
					"pool_amount": amount,
					"standard_absorbed": 0,
				}
				for t, amount in OVERHEAD_POOL.items()
			],
			FG,
		)
		fg_lines = [line for line in lines if line["account"] == FG]
		self.assertEqual(len(fg_lines), 1)
		self.assertEqual((fg_lines[0]["debit"], fg_lines[0]["credit"]), (320000, 0))
		self.assertFalse([line for line in lines if line["account"].endswith("Absorption")])
		self.assertEqual(sum(line["credit"] for line in lines), 320000)

	def test_absorption_pct_without_standard_is_undefined(self):
		self.assertIsNone(absorption_pct(100, 0))
