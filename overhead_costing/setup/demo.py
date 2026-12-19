"""Idempotent loader for the assignment's sample data (section 5).

Run the steps in the order the specification prescribes:

    bench --site acr.local execute overhead_costing.setup.demo.setup_masters
    bench --site acr.local execute overhead_costing.setup.demo.load_month1
    bench --site acr.local execute overhead_costing.setup.demo.run_acr --kwargs "{'month': 1}"
    bench --site acr.local execute overhead_costing.setup.demo.load_month2_stock_entries
    bench --site acr.local execute overhead_costing.setup.demo.load_month2_overhead
    bench --site acr.local execute overhead_costing.setup.demo.run_acr --kwargs "{'month': 2}"

or everything at once with ``overhead_costing.setup.demo.run_all``. ``install-app`` runs the
first two steps automatically on a fresh site (``overhead_costing.setup.install.after_install``).
Every step skips work that already exists, so re-running is safe. ``run_acr`` can stop at draft
(``'submit': 0``) so the buttons can be shown in the UI.

Assumptions (also in docs/design_note.md):
* Month 1 = October 2026, Month 2 = November 2026 (fiscal year Apr 2026 - Mar 2027).
* One raw material valued at 1,000 per unit; every cost in section 5 is a multiple of 1,000,
  so each run consumes ``cost / 1,000`` units and the finished good is valued at exactly the cost.
* Month 2 runs have no warehouse in the specification; WH-1 is used.
* Overheads are booked by Journal Entry: Dr each expense account, Cr "Overheads Payable".
"""

import frappe
from frappe.utils import add_days, flt, getdate

COMPANY = "Precision Products Ltd"
ABBR = "PPL"
CURRENCY = "INR"
COUNTRY = "India"

FY_START, FY_END = "2026-04-01", "2027-03-31"
MONTHS = {
	1: ("2026-10-01", "2026-10-31"),
	2: ("2026-11-01", "2026-11-30"),
}

RM_ITEM = "RM-001"
RM_RATE = 1000
RM_STORE = "Raw Material Store"
PRODUCTS = ("Product A", "Product B")
FG_WAREHOUSES = [f"WH-{i}" for i in range(1, 8)]

FACTORY_OVERHEADS = "Factory Overheads"
ABSORPTION_GROUP = "Overhead Absorption"
FG_ACCOUNT = "Finished Goods"
FG_ADJUSTMENT_ACCOUNT = "Finished Goods - Overhead Adjustment"
OVERHEADS_PAYABLE = "Overheads Payable"

# section 5.1 (Month 2 actuals are the same eight amounts)
OVERHEAD_POOL = {
	"Direct Manpower": 30000,
	"Factory Utility": 40000,
	"Indirect Manpower": 50000,
	"Repairs & Maintenance": 60000,
	"Quality Control and Testing": 40000,
	"Factory Rent": 70000,
	"Factory Insurance": 20000,
	"Production Consumables": 10000,
}

# section 5.2: (run, warehouse, item, qty, cost before overhead)
MONTH1_RUNS = [
	(1, "WH-1", "Product A", 100, 1500000),
	(2, "WH-1", "Product B", 50, 800000),
	(3, "WH-2", "Product A", 40, 590000),
	(4, "WH-3", "Product B", 36, 550000),
	(5, "WH-1", "Product A", 20, 305000),
	(6, "WH-1", "Product B", 10, 149000),
	(7, "WH-2", "Product A", 180, 2600000),
	(8, "WH-3", "Product B", 30, 460000),
	(9, "WH-4", "Product A", 200, 3100000),
	(10, "WH-2", "Product B", 400, 5800000),
	(11, "WH-5", "Product A", 350, 5100000),
	(12, "WH-6", "Product B", 320, 4850000),
	(13, "WH-7", "Product A", 260, 3910000),
	(14, "WH-2", "Product B", 370, 5550000),
	(15, "WH-5", "Product A", 410, 6100000),
	(16, "WH-6", "Product B", 510, 5640000),
	(17, "WH-7", "Product A", 260, 3800000),
]

# section 5.3 (no warehouse given -> WH-1)
MONTH2_RUNS = [
	(1, "WH-1", "Product A", 200, 2500000),
	(2, "WH-1", "Product B", 300, 2000000),
]


# ---------------------------------------------------------------------- entry points
def run_all():
	setup_masters()
	load_month1()
	month1 = run_acr(month=1)
	load_month2_stock_entries()
	load_month2_overhead()
	month2 = run_acr(month=2)
	return {"month1": month1, "month2": month2}


def setup_masters(company=COMPANY):
	ensure_setup_complete()
	ensure_fiscal_year()
	setup_company_masters(company)
	return f"Masters ready for {company}"


def load_month1(company=COMPANY):
	start, end = MONTHS[1]
	make_material_receipt(company, qty=60000, posting_date=start, key="Overhead demo: raw material receipt")
	entries = []
	for run, warehouse, item, qty, cost in MONTH1_RUNS:
		entries.append(
			make_manufacture_entry(
				company,
				item,
				qty,
				cost,
				fg_warehouse=warehouse,
				posting_date=add_days(start, run),
				key=f"Overhead demo: Month 1 run {run}",
			)
		)
	journal = make_overhead_journal(company, OVERHEAD_POOL, posting_date=add_days(end, -1), month=1)
	return {"stock_entries": entries, "overhead_journal": journal}


def load_month2_stock_entries(company=COMPANY):
	start, _end = MONTHS[2]
	entries = []
	for run, warehouse, item, qty, cost in MONTH2_RUNS:
		entries.append(
			make_manufacture_entry(
				company,
				item,
				qty,
				cost,
				fg_warehouse=warehouse,
				posting_date=add_days(start, 3 + 7 * run),
				key=f"Overhead demo: Month 2 run {run}",
			)
		)
	summary = frappe.get_all(
		"Stock Entry",
		filters={"name": ["in", entries]},
		fields=[
			"name",
			"custom_total_standard_overhead",
			"custom_standard_rate_source",
			"total_incoming_value",
		],
	)
	return summary


def load_month2_overhead(company=COMPANY):
	_start, end = MONTHS[2]
	return make_overhead_journal(company, OVERHEAD_POOL, posting_date=end, month=2)


def run_acr(month=1, submit=1, company=COMPANY):
	from_date, to_date = MONTHS[int(month)]
	existing = frappe.db.get_value(
		"Actual Cost Run",
		{"company": company, "from_date": from_date, "to_date": to_date, "docstatus": ["<", 2]},
		"name",
	)
	acr = frappe.get_doc("Actual Cost Run", existing) if existing else frappe.new_doc("Actual Cost Run")
	if acr.docstatus == 0:
		acr.update(
			{
				"company": company,
				"from_date": from_date,
				"to_date": to_date,
				"fg_adjustment_account": account_name(FG_ADJUSTMENT_ACCOUNT, company),
			}
		)
		acr.save()
		acr.fetch_records()
		acr.run_actual_cost()
		if int(submit):
			acr.submit()

	return summarise_acr(acr)


def summarise_acr(acr):
	first = acr.production_runs[0] if acr.production_runs else None
	journal = None
	if acr.journal_entry:
		journal = frappe.db.get_value(
			"Journal Entry", acr.journal_entry, ["name", "total_debit", "total_credit"], as_dict=True
		)
	return {
		"name": acr.name,
		"docstatus": acr.docstatus,
		"total_pool": acr.total_pool,
		"total_standard": acr.total_standard,
		"total_difference": acr.total_difference,
		"total_cost_before_overhead": acr.total_cost_before_overhead,
		"total_allocated": acr.total_allocated,
		"total_cost_after_overhead": acr.total_cost_after_overhead,
		"allocation_ok": acr.allocation_ok,
		"run_1": first
		and {
			"stock_entry": first.stock_entry,
			"new_unit_cost": first.new_unit_cost,
			"absorption_pct": first.absorption_pct,
		},
		"variance": [
			(r.expense_type, r.standard_absorbed, r.pool_amount, r.difference, r.status)
			for r in acr.overhead_expenses
		],
		"journal_entry": journal,
	}


# ---------------------------------------------------------------------- site / company
def ensure_setup_complete():
	if frappe.db.a_row_exists("Company"):
		return

	from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

	setup_complete(
		{
			"currency": CURRENCY,
			"full_name": "Administrator",
			"company_name": COMPANY,
			"timezone": "Asia/Kolkata",
			"company_abbr": ABBR,
			"industry": "Manufacturing",
			"country": COUNTRY,
			"fy_start_date": FY_START,
			"fy_end_date": FY_END,
			"language": "english",
			"company_tagline": "Overhead costing demo",
			# no email/password: the wizard would otherwise create an extra System Manager user
			"chart_of_accounts": "Standard",
		}
	)


def ensure_fiscal_year():
	if frappe.db.get_value(
		"Fiscal Year", {"year_start_date": ["<=", MONTHS[1][0]], "year_end_date": [">=", MONTHS[2][1]]}
	):
		return
	frappe.get_doc(
		{
			"doctype": "Fiscal Year",
			"year": "2026-2027",
			"year_start_date": FY_START,
			"year_end_date": FY_END,
		}
	).insert(ignore_if_duplicate=True)


def ensure_company(company, abbr):
	"""Used by the tests: a company with the standard chart of accounts."""
	if not frappe.db.exists("Company", company):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": company,
				"abbr": abbr,
				"default_currency": CURRENCY,
				"country": COUNTRY,
				"create_chart_of_accounts_based_on": "Standard Template",
				"chart_of_accounts": "Standard",
			}
		).insert()
	return company


def setup_company_masters(company):
	"""Accounts, warehouses, items and the eight Overhead Expense Types for ``company``."""
	accounts = setup_accounts(company)
	setup_warehouses(company, accounts["finished_goods"])
	setup_items()
	setup_expense_types(company)
	return accounts


def setup_accounts(company):
	indirect = find_group(company, "Indirect Expenses", root_type="Expense")
	overhead_group = ensure_account(company, FACTORY_OVERHEADS, indirect, is_group=1)
	absorption_group = ensure_account(company, ABSORPTION_GROUP, indirect, is_group=1)
	for expense_type in OVERHEAD_POOL:
		ensure_account(company, expense_type, overhead_group, account_type="Indirect Expense")
		ensure_account(company, f"{expense_type} - Absorption", absorption_group)

	stock_assets = find_group(company, "Stock Assets", root_type="Asset")
	finished_goods = ensure_account(company, FG_ACCOUNT, stock_assets, account_type="Stock")
	# not of type Stock: it is the "Dr Finished Goods" side of the ACR journal (see design note)
	fg_adjustment = ensure_account(company, FG_ADJUSTMENT_ACCOUNT, stock_assets)

	liabilities = find_group(company, "Current Liabilities", root_type="Liability")
	payable = ensure_account(company, OVERHEADS_PAYABLE, liabilities)

	return {"finished_goods": finished_goods, "fg_adjustment": fg_adjustment, "payable": payable}


def find_group(company, account_name, root_type):
	name = frappe.db.get_value(
		"Account", {"company": company, "account_name": account_name, "is_group": 1}, "name"
	) or frappe.db.get_value(
		"Account", {"company": company, "root_type": root_type, "is_group": 1}, "name", order_by="lft asc"
	)
	if not name:
		frappe.throw(f"No {root_type} group account found for {company}")
	return name


def ensure_account(company, name, parent, is_group=0, account_type=None):
	existing = frappe.db.get_value("Account", {"company": company, "account_name": name}, "name")
	if existing:
		return existing
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"company": company,
				"account_name": name,
				"parent_account": parent,
				"is_group": is_group,
				"account_type": account_type,
			}
		)
		.insert()
		.name
	)


def account_name(name, company):
	return frappe.db.get_value("Account", {"company": company, "account_name": name}, "name")


def warehouse_name(name, company):
	abbr = frappe.get_cached_value("Company", company, "abbr")
	return f"{name} - {abbr}"


def setup_warehouses(company, finished_goods_account):
	parent = frappe.db.get_value("Warehouse", {"company": company, "is_group": 1}, "name", order_by="lft asc")
	for name in [RM_STORE, *FG_WAREHOUSES]:
		full_name = warehouse_name(name, company)
		if frappe.db.exists("Warehouse", full_name):
			continue
		frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": name,
				"company": company,
				"parent_warehouse": parent,
				# finished-goods warehouses post to the Finished Goods stock account;
				# the raw material store uses the company's default inventory account
				"account": finished_goods_account if name != RM_STORE else None,
			}
		).insert()


def setup_items():
	group = "Products" if frappe.db.exists("Item Group", "Products") else "All Item Groups"
	rm_group = "Raw Material" if frappe.db.exists("Item Group", "Raw Material") else group
	for item_code, item_group, rate in [
		(PRODUCTS[0], group, 0),
		(PRODUCTS[1], group, 0),
		(RM_ITEM, rm_group, RM_RATE),
	]:
		if frappe.db.exists("Item", item_code):
			continue
		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": item_code,
				"item_name": item_code if item_code != RM_ITEM else "Raw Material",
				"item_group": item_group,
				"stock_uom": "Nos",
				"is_stock_item": 1,
				"include_item_in_manufacturing": 1,
				"valuation_rate": rate,
			}
		).insert()


def setup_expense_types(company):
	for expense_type in OVERHEAD_POOL:
		if frappe.db.exists("Overhead Expense Type", {"company": company, "expense_type_name": expense_type}):
			continue
		frappe.get_doc(
			{
				"doctype": "Overhead Expense Type",
				"expense_type_name": expense_type,
				"company": company,
				"expense_account": account_name(expense_type, company),
				"absorption_account": account_name(f"{expense_type} - Absorption", company),
			}
		).insert()


# ---------------------------------------------------------------------- transactions
def make_material_receipt(company, qty, posting_date, key, rate=RM_RATE):
	existing = frappe.db.get_value("Stock Entry", {"company": company, "remarks": key, "docstatus": 1})
	if existing:
		return existing
	se = frappe.new_doc("Stock Entry")
	se.update(
		{
			"purpose": "Material Receipt",
			"stock_entry_type": "Material Receipt",
			"company": company,
			"posting_date": posting_date,
			"posting_time": "08:00:00",
			"set_posting_time": 1,
			"remarks": key,
		}
	)
	se.append(
		"items",
		{
			"item_code": RM_ITEM,
			"t_warehouse": warehouse_name(RM_STORE, company),
			"qty": qty,
			"basic_rate": rate,
			"set_basic_rate_manually": 1,
		},
	)
	se.insert()
	se.submit()
	return se.name


def make_manufacture_entry(
	company,
	item_code,
	qty,
	cost,
	fg_warehouse,
	posting_date,
	key,
	rm_rate=RM_RATE,
	submit=True,
	posting_time="10:00:00",
):
	"""A Manufacture Stock Entry whose finished good is valued at ``cost`` (before overhead)."""
	existing = frappe.db.get_value("Stock Entry", {"company": company, "remarks": key, "docstatus": 1})
	if existing:
		return existing

	rm_qty = flt(cost) / rm_rate
	if rm_qty != int(rm_qty):
		frappe.throw(f"Cost {cost} must be a multiple of the raw material rate {rm_rate}")

	se = frappe.new_doc("Stock Entry")
	se.update(
		{
			"purpose": "Manufacture",
			"stock_entry_type": "Manufacture",
			"company": company,
			"posting_date": getdate(posting_date),
			"posting_time": posting_time,
			"set_posting_time": 1,
			"remarks": key,
		}
	)
	se.append(
		"items",
		{"item_code": RM_ITEM, "s_warehouse": warehouse_name(RM_STORE, company), "qty": int(rm_qty)},
	)
	se.append(
		"items",
		{
			"item_code": item_code,
			"t_warehouse": warehouse_name(fg_warehouse, company),
			"qty": qty,
			"is_finished_item": 1,
		},
	)
	se.insert()
	if submit:
		se.submit()
	return se.name


def make_overhead_journal(company, amounts, posting_date, month):
	key = f"Overhead demo: Month {month} actual overheads"
	existing = frappe.db.get_value("Journal Entry", {"company": company, "user_remark": key, "docstatus": 1})
	if existing:
		return existing

	cost_center = frappe.get_cached_value("Company", company, "cost_center")
	je = frappe.new_doc("Journal Entry")
	je.update(
		{
			"voucher_type": "Journal Entry",
			"company": company,
			"posting_date": posting_date,
			"user_remark": key,
		}
	)
	for expense_type, amount in amounts.items():
		je.append(
			"accounts",
			{
				"account": account_name(expense_type, company),
				"debit_in_account_currency": amount,
				"cost_center": cost_center,
			},
		)
	je.append(
		"accounts",
		{
			"account": account_name(OVERHEADS_PAYABLE, company),
			"credit_in_account_currency": sum(amounts.values()),
			"cost_center": cost_center,
		},
	)
	je.insert()
	je.submit()
	return je.name
