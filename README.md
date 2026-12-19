## Overhead Costing

ERPNext v15 app for the manufacturing overhead assignment:

1. **Month-end Actual Cost Run (ACR)**: collects the period's actual overhead per expense type,
   allocates it to that period's Manufacture Stock Entries in proportion to cost, and posts it to
   Finished Goods.
2. **Standard costing during the month**: each new Manufacture Stock Entry carries a standard
   overhead per unit, taken from the last submitted ACR.
3. **Month-end true-up**: the next ACR compares standard absorbed with actual incurred, per
   expense type, and posts the difference.

No ERPNext or Frappe file is modified. The app adds DocTypes, Custom Fields on Stock Entry
(shipped as a fixture) and two `doc_events` hooks.

| Document | Purpose |
|---|---|
| `docs/design_note.md` | Part 1 design note: DocTypes, accounts, posting approach, assumptions, weaknesses |
| `docs/written_answers.md` | Part 5 written answers |
| `docs/test_results.txt` | Output of the automated test run |

### Requirements

* Frappe and ERPNext **version-15**. Developed and tested on frappe 15.131.0 and erpnext 15.129.0.
* Perpetual inventory enabled on the company (the ERPNext default).

### Installation

```bash
cd ~/frappe-bench
bench get-app <path-or-url-of-this-repo> --branch develop
bench --site <site> install-app overhead_costing   # creates DocTypes and the Stock Entry custom fields
bench --site <site> clear-cache
```

### Load the sample data (section 5 of the assignment)

The loader is idempotent, so each step skips anything that already exists. Run the steps in the
order the assignment prescribes. On a fresh site the first step also completes the ERPNext setup
wizard (company **Precision Products Ltd**, INR, fiscal year Apr 2026 to Mar 2027).

```bash
# masters: accounts, WH-1..WH-7, Product A/B, RM-001, the eight Overhead Expense Types
bench --site <site> execute overhead_costing.setup.demo.setup_masters

# Month 1 (October 2026): raw material receipt, the 17 Manufacture Stock Entries, overhead journal
bench --site <site> execute overhead_costing.setup.demo.load_month1

# Month 1 ACR. Leave out "submit": 0 to fetch, allocate and submit in one go.
# With "submit": 0 it stops at a computed draft, which you can open and submit in the UI.
bench --site <site> execute overhead_costing.setup.demo.run_acr --kwargs "{'month': 1, 'submit': 0}"

# after the Month 1 ACR is submitted: Month 2 (November 2026) entries pick up the standard
bench --site <site> execute overhead_costing.setup.demo.load_month2_stock_entries
bench --site <site> execute overhead_costing.setup.demo.load_month2_overhead
bench --site <site> execute overhead_costing.setup.demo.run_acr --kwargs "{'month': 2, 'submit': 0}"
```

`overhead_costing.setup.demo.run_all` runs every step and submits both ACRs.

To work in the UI instead, create the ACR by hand: **Actual Cost Run > New**, then set the Company,
From/To Date and *Finished Goods Overhead Adjustment Account*
(`Finished Goods - Overhead Adjustment - PPL`). Save, then click **Fetch Records**, then
**Run Actual Cost**, then Submit.

Expected results (these match the assignment's self-check values):

| | Month 1 | Month 2 |
|---|---|---|
| Overhead pool | 320,000.00 | 320,000.00 |
| Total cost before overhead | 50,804,000.00 | 4,500,000.00 |
| Total after allocation | 51,124,000.00 | 4,820,000.00 |
| Run 1 new unit cost | 15,094.48 | 13,388.89 |
| Standard absorbed | 0.00 | 46,451.92 |
| Difference (standard - actual) | -320,000.00 (status: No Standard) | -273,548.08 (all under-absorbed) |
| Journal Entry | Dr FG adjustment 320,000 / Cr expenses 320,000 | Dr Absorption 46,451.92 + FG adjustment 273,548.08 / Cr expenses 320,000 |

### Run the tests

```bash
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app overhead_costing
```

The tests create their own company (`_Test Overhead Costing Co`) and roll every test back, so they
do not depend on the demo data and do not change it. Use a development or test site. On a site
without any company, the `before_tests` hook first runs ERPNext's own test setup.

### Roles

| Role | Overhead Expense Type | Actual Cost Run | Standard Overhead Rate |
|---|---|---|---|
| Accounts Manager | full | create, fetch, run, **submit, cancel** | read |
| Accounts User | read | create, fetch, run (no submit) | read |
| Manufacturing Manager | read | create, fetch, run (no submit) | read |
| Manufacturing User, Stock User | - | - | read |

Standard Overhead Rates are only created and deleted by the ACR (`in_create`), never by hand.
The optional stretch idea "role-based permissions for running and submitting an ACR" is covered
by the table above and by a test.

### Development

```bash
cd apps/overhead_costing
pre-commit install          # ruff (lint + format), prettier, eslint
```

### License

MIT
