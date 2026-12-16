"""End-to-end tests: Stock Entry standard overhead, Actual Cost Run postings, cancellation,
integrity checks and permissions. Each test runs inside a savepoint that is rolled back.

Uses its own company (not the demo company) and the section 5 sample data.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt

from overhead_costing.overhead_costing.costing import ZeroAllocationBaseError
from overhead_costing.overhead_costing.doctype.actual_cost_run.actual_cost_run import (
	OverlappingActualCostRunError,
	StockEntryAlreadyCostedError,
)
from overhead_costing.setup import demo

COMPANY = "_Test Overhead Costing Co"
ABBR = "_TOC"
M1_FROM, M1_TO = demo.MONTHS[1]
M2_FROM, M2_TO = demo.MONTHS[2]


class TestActualCostRun(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		demo.ensure_fiscal_year()
		demo.ensure_company(COMPANY, ABBR)
		demo.setup_company_masters(COMPANY)
		cls.fg_adjustment = demo.account_name(demo.FG_ADJUSTMENT_ACCOUNT, COMPANY)
		cls.expense_types = frappe.get_all(
			"Overhead Expense Type",
			filters={"company": COMPANY},
			fields=["name", "expense_type_name", "expense_account", "absorption_account"],
		)

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("oc_test")
		demo.make_material_receipt(COMPANY, qty=60000, posting_date=M1_FROM, key="test receipt")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="oc_test")

	# ------------------------------------------------------------------ helpers
	def make_runs(self, runs, month, submit=True):
		start = demo.MONTHS[month][0]
		return [
			demo.make_manufacture_entry(
				COMPANY,
				item,
				qty,
				cost,
				fg_warehouse=warehouse,
				posting_date=add_days(start, idx + 1),
				key=f"test M{month} run {run}",
				submit=submit,
			)
			for idx, (run, warehouse, item, qty, cost) in enumerate(runs)
		]

	def book_overhead(self, month, amounts=None):
		date = demo.MONTHS[month][1]
		return demo.make_overhead_journal(COMPANY, amounts or demo.OVERHEAD_POOL, date, month=f"{month}-test")

	def new_acr(self, from_date, to_date, compute=True):
		acr = frappe.get_doc(
			{
				"doctype": "Actual Cost Run",
				"company": COMPANY,
				"from_date": from_date,
				"to_date": to_date,
				"fg_adjustment_account": self.fg_adjustment,
			}
		).insert()
		if compute:
			acr.fetch_records()
			acr.run_actual_cost()
		return acr

	def month1_acr(self, submit=True):
		self.make_runs(demo.MONTH1_RUNS, 1)
		self.book_overhead(1)
		acr = self.new_acr(M1_FROM, M1_TO)
		if submit:
			acr.submit()
		return acr

	def gl_balance(self, account, voucher_no=None):
		filters = {"account": account, "is_cancelled": 0, "company": COMPANY}
		if voucher_no:
			filters["voucher_no"] = voucher_no
		rows = frappe.get_all("GL Entry", filters=filters, fields=["sum(debit - credit) as bal"])
		return flt(rows[0].bal, 2) if rows else 0.0

	def je_lines(self, name):
		return frappe.get_all(
			"Journal Entry Account", filters={"parent": name}, fields=["account", "debit", "credit"]
		)

	# ------------------------------------------------------------------ Part 2: Month 1
	def test_month1_self_check_values(self):
		acr = self.month1_acr()

		self.assertEqual(acr.total_pool, 320000)
		self.assertEqual(acr.total_cost_before_overhead, 50804000)
		self.assertEqual(acr.total_allocated, 320000)
		self.assertEqual(acr.total_cost_after_overhead, 51124000)
		self.assertTrue(acr.allocation_ok)
		self.assertEqual(len(acr.production_runs), 17)
		self.assertAlmostEqual(flt(acr.production_runs[0].new_unit_cost, 2), 15094.48)
		self.assertIsNone(acr.production_runs[0].absorption_pct)

		# allocation equals the pool per expense type, exactly
		for expense in acr.overhead_expenses:
			allocated = sum(
				r.allocated_amount for r in acr.run_allocations if r.expense_type == expense.expense_type
			)
			self.assertEqual(flt(allocated, 2), expense.pool_amount)

		# Month 1 journal: Dr FG adjustment 320,000 / Cr each expense account its pool
		lines = self.je_lines(acr.journal_entry)
		self.assertEqual(sum(r.debit for r in lines), 320000)
		self.assertEqual(sum(r.credit for r in lines), 320000)
		fg = [r for r in lines if r.account == self.fg_adjustment]
		self.assertEqual([(r.debit, r.credit) for r in fg], [(320000, 0)])
		for t in self.expense_types:
			self.assertEqual(self.gl_balance(t.expense_account), 0)

		# standard rates (formula 5), valid from the day after the period
		rates = frappe.get_all(
			"Standard Overhead Rate", filters={"source_acr": acr.name}, fields=["item_code", "valid_from"]
		)
		self.assertEqual(len(rates), 16)
		self.assertEqual({str(r.valid_from) for r in rates}, {add_days(M1_TO, 1)})

	# ------------------------------------------------------------------ Part 3: standard on Stock Entry
	def test_stock_entry_carries_standard_overhead(self):
		acr = self.month1_acr()
		se_name = self.make_runs(demo.MONTH2_RUNS[:1], 2)[0]
		se = frappe.get_doc("Stock Entry", se_name)

		rates = dict(
			frappe.get_all(
				"Standard Overhead Rate",
				filters={"source_acr": acr.name, "item_code": "Product A"},
				fields=["expense_type", "rate"],
				as_list=True,
			)
		)
		self.assertEqual(len(se.custom_standard_cost_allocation), 8)
		for row in se.custom_standard_cost_allocation:
			self.assertEqual(row.amount, flt(rates[row.expense_type] * 200, 2))
		total = flt(sum(r.amount for r in se.custom_standard_cost_allocation), 2)
		self.assertEqual(se.custom_total_standard_overhead, total)
		self.assertEqual(se.custom_standard_rate_source, acr.name)

		fg_row = next(d for d in se.items if d.is_finished_item)
		self.assertEqual(fg_row.amount, flt(2500000 + total, 2))

		# GL: Dr Finished Goods (stock) incl. standard, Cr each absorption account
		absorbed = sum(self.gl_balance(t.absorption_account, se_name) for t in self.expense_types)
		self.assertEqual(flt(absorbed, 2), -total)
		fg_account = demo.account_name(demo.FG_ACCOUNT, COMPANY)
		self.assertEqual(self.gl_balance(fg_account, se_name), flt(2500000 + total, 2))

		# cancelling the Stock Entry reverses the absorption
		se.cancel()
		for t in self.expense_types:
			self.assertEqual(self.gl_balance(t.absorption_account), 0)

	def test_no_standard_rate_values_at_material_cost(self):
		se = frappe.get_doc("Stock Entry", self.make_runs(demo.MONTH1_RUNS[:1], 1)[0])
		self.assertEqual(se.custom_standard_cost_allocation, [])
		self.assertFalse(se.custom_total_standard_overhead)
		self.assertEqual(se.additional_costs, [])
		self.assertEqual(next(d for d in se.items if d.is_finished_item).amount, 1500000)

	def test_resave_rebuilds_rows_and_keeps_other_additional_costs(self):
		self.month1_acr()
		se = frappe.get_doc("Stock Entry", self.make_runs(demo.MONTH2_RUNS[:1], 2, submit=False)[0])
		freight = demo.account_name("Freight and Forwarding Charges", COMPANY) or demo.account_name(
			"Miscellaneous Expenses", COMPANY
		)
		se.append("additional_costs", {"expense_account": freight, "description": "Freight", "amount": 500})
		se.save()
		se.save()

		absorption = {t.absorption_account for t in self.expense_types}
		self.assertEqual(len([r for r in se.additional_costs if r.expense_account in absorption]), 8)
		self.assertEqual([r.amount for r in se.additional_costs if r.expense_account == freight], [500])
		self.assertEqual(len(se.custom_standard_cost_allocation), 8)

	# ------------------------------------------------------------------ Part 4: true-up
	def test_month2_true_up_under_absorbed(self):
		self.month1_acr()
		se_names = self.make_runs(demo.MONTH2_RUNS, 2)
		self.book_overhead(2)
		acr = self.new_acr(M2_FROM, M2_TO)

		standards = frappe.get_all(
			"Stock Entry", filters={"name": ["in", se_names]}, pluck="custom_total_standard_overhead"
		)
		self.assertEqual(acr.total_cost_before_overhead, 4500000)  # standard excluded from the base
		self.assertEqual(acr.total_standard, flt(sum(standards), 2))
		self.assertEqual(acr.total_pool, 320000)
		self.assertTrue(acr.allocation_ok)
		self.assertAlmostEqual(acr.production_runs[0].distribution_factor, 100 * 2500000 / 4500000, places=5)
		for run in acr.production_runs:
			expected = (run.allocated_overhead / run.standard_overhead - 1) * 100
			self.assertAlmostEqual(run.absorption_pct, expected, places=4)
			self.assertEqual(run.fg_adjustment, flt(run.allocated_overhead - run.standard_overhead, 2))
		for row in acr.overhead_expenses:
			self.assertEqual(row.difference, flt(row.standard_absorbed - row.pool_amount, 2))
			self.assertEqual(row.status, "Under-absorbed")

		acr.submit()
		self.assert_true_up_posted(acr)
		lines = self.je_lines(acr.journal_entry)
		fg = [(r.debit, r.credit) for r in lines if r.account == self.fg_adjustment]
		self.assertEqual(fg, [(flt(320000 - acr.total_standard, 2), 0)])

	def test_month2_true_up_over_absorbed(self):
		self.month1_acr()
		self.make_runs(demo.MONTH2_RUNS, 2)
		self.book_overhead(2, {name: 100 for name in demo.OVERHEAD_POOL})  # actual 800 << standard
		acr = self.new_acr(M2_FROM, M2_TO)
		self.assertTrue(all(row.status == "Over-absorbed" for row in acr.overhead_expenses))
		self.assertTrue(all(run.absorption_pct < 0 for run in acr.production_runs))

		acr.submit()
		self.assert_true_up_posted(acr)
		lines = self.je_lines(acr.journal_entry)
		fg = [(r.debit, r.credit) for r in lines if r.account == self.fg_adjustment]
		self.assertEqual(fg, [(0, flt(acr.total_standard - 800, 2))])

	def assert_true_up_posted(self, acr):
		lines = self.je_lines(acr.journal_entry)
		self.assertEqual(flt(sum(r.debit for r in lines), 2), flt(sum(r.credit for r in lines), 2))
		# absorption accounts cleared, expense accounts cleared for the period
		for t in self.expense_types:
			self.assertEqual(self.gl_balance(t.absorption_account), 0)
			self.assertEqual(self.gl_balance(t.expense_account), 0)

	# ------------------------------------------------------------------ integrity
	def test_overlapping_period_is_rejected(self):
		self.month1_acr()
		with self.assertRaises(OverlappingActualCostRunError):
			self.new_acr(add_days(M1_TO, -5), add_days(M1_TO, 5), compute=False)

	def test_stock_entry_cannot_be_in_two_submitted_runs(self):
		acr = self.month1_acr()
		other = self.new_acr(M2_FROM, M2_TO, compute=False)
		other.append("production_runs", {"stock_entry": acr.production_runs[0].stock_entry})
		with self.assertRaises(StockEntryAlreadyCostedError):
			other.save()

	def test_manufacture_cannot_be_backdated_into_costed_period(self):
		self.month1_acr()
		with self.assertRaisesRegex(
			frappe.ValidationError, "falls in the period of submitted Actual Cost Run"
		):
			demo.make_manufacture_entry(
				COMPANY, "Product A", 10, 100000, "WH-1", posting_date=M1_TO, key="test backdated run"
			)

	def test_stale_snapshot_cannot_be_submitted(self):
		self.make_runs(demo.MONTH1_RUNS[:3], 1)
		self.book_overhead(1)
		acr = self.new_acr(M1_FROM, M1_TO)
		demo.make_manufacture_entry(
			COMPANY, "Product A", 10, 100000, "WH-1", posting_date=M1_TO, key="test late run"
		)
		with self.assertRaisesRegex(frappe.ValidationError, "changed after Fetch Records"):
			acr.submit()

	# ------------------------------------------------------------------ cancellation
	def test_cancel_reverses_journal_and_removes_rates(self):
		acr = self.month1_acr()
		acr.cancel()

		self.assertEqual(frappe.db.get_value("Journal Entry", acr.journal_entry, "docstatus"), 2)
		self.assertEqual(self.gl_balance(self.fg_adjustment), 0)
		self.assertEqual(frappe.db.count("Standard Overhead Rate", {"source_acr": acr.name}), 0)
		# the period can be costed again
		self.new_acr(M1_FROM, M1_TO).submit()

	def test_stock_entry_in_submitted_run_cannot_be_cancelled(self):
		acr = self.month1_acr()
		se = frappe.get_doc("Stock Entry", acr.production_runs[0].stock_entry)
		with self.assertRaises(frappe.LinkExistsError):
			se.cancel()

	def test_run_whose_rates_were_used_cannot_be_cancelled(self):
		acr = self.month1_acr()
		self.make_runs(demo.MONTH2_RUNS[:1], 2)
		with self.assertRaises(frappe.LinkExistsError):
			frappe.get_doc("Actual Cost Run", acr.name).cancel()

	# ------------------------------------------------------------------ zero cases
	def test_zero_pool_posts_nothing(self):
		self.make_runs(demo.MONTH1_RUNS[:2], 1)
		acr = self.new_acr(M1_FROM, M1_TO)
		self.assertTrue(acr.allocation_ok)
		acr.submit()
		self.assertFalse(acr.journal_entry)
		rates = frappe.get_all("Standard Overhead Rate", filters={"source_acr": acr.name}, pluck="rate")
		self.assertTrue(rates)
		self.assertTrue(all(rate == 0 for rate in rates))

	def test_pool_without_production_cannot_be_allocated(self):
		self.book_overhead(1)
		acr = self.new_acr(M1_FROM, M1_TO, compute=False)
		acr.fetch_records()
		with self.assertRaises(ZeroAllocationBaseError):
			acr.run_actual_cost()

	# ------------------------------------------------------------------ permissions
	def test_permissions(self):
		self.make_runs(demo.MONTH1_RUNS[:2], 1)
		self.book_overhead(1)
		acr = self.new_acr(M1_FROM, M1_TO, compute=False)

		accounts_user = make_user("oc.accounts.user@example.com", ["Accounts User"])
		stock_user = make_user("oc.stock.user@example.com", ["Stock User"])

		frappe.set_user(stock_user)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc("Actual Cost Run", acr.name).fetch_records()

		frappe.set_user(accounts_user)
		doc = frappe.get_doc("Actual Cost Run", acr.name)
		doc.fetch_records()  # Accounts User may prepare the run ...
		doc.run_actual_cost()
		with self.assertRaises(frappe.PermissionError):
			doc.submit()  # ... but only an Accounts Manager may post it

		frappe.set_user("Administrator")
		doc = frappe.get_doc("Actual Cost Run", acr.name)
		doc.submit()
		self.assertTrue(doc.journal_entry)


def make_user(email, roles):
	if not frappe.db.exists("User", email):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": email.split("@")[0], "send_welcome_email": 0}
		)
		user.insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.add_roles(*roles)
	return email
