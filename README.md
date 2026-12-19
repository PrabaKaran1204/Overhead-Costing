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

### Installation (from the zip)

```bash
unzip overhead_costing.zip -d ~/                 # gives ~/overhead_costing (a git repo, branch develop)
cd ~/frappe-bench
bench get-app ~/overhead_costing                 # a local folder works because it is a git repo
bench --site <site> install-app overhead_costing # also loads the demo data, see below
bench --site <site> clear-cache
```

A new site for the demo: `bench new-site <site> --install-app erpnext --install-app overhead_costing`.

### Demo data (section 5 of the assignment)

On a fresh site, `install-app` loads the demo automatically:

* the setup wizard, if it has not been completed (company **Precision Products Ltd** / PPL, INR,
  fiscal year Apr 2026 to Mar 2027, chart of accounts *Standard*)
* masters: overhead, absorption, Finished Goods and payable accounts, `WH-1`..`WH-7`,
  `Raw Material Store`, Product A/B, `RM-001`, the eight Overhead Expense Types
* Month 1 (October 2026): raw material receipt, the 17 submitted Manufacture Stock Entries and the
  overhead Journal Entry of 320,000

Log in as Administrator and continue in the UI from step 1 below. Month 2 and both Actual Cost Runs
are not preloaded: Month 2 entries take their standard overhead from the submitted Month 1 ACR.

**When the demo is skipped.** The demo is only added to a fresh site. Install skips it, prints
why and prints the manual commands when:

* the site already has a company other than Precision Products Ltd (existing data is never changed)
* `bench --site <site> set-config overhead_costing_skip_demo 1` was run before install, or
* the environment variable `OVERHEAD_COSTING_SKIP_DEMO=1` is set.

If loading fails, the app install still succeeds. The demo changes are rolled back, the traceback
goes to the Error Log and the manual commands are printed.

**Manual / remaining steps.** Every loader is idempotent, so each step skips what already exists:

```bash
# the part install-app runs
bench --site <site> execute overhead_costing.setup.demo.setup_masters
bench --site <site> execute overhead_costing.setup.demo.load_month1

# 1. Month 1 ACR. "submit": 0 stops at a computed draft that you open and submit in the UI.
bench --site <site> execute overhead_costing.setup.demo.run_acr --kwargs "{'month': 1, 'submit': 0}"

# 2. after the Month 1 ACR is submitted: Month 2 (November 2026) entries pick up the standard
bench --site <site> execute overhead_costing.setup.demo.load_month2_stock_entries
bench --site <site> execute overhead_costing.setup.demo.load_month2_overhead

# 3. Month 2 ACR (the true-up)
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
