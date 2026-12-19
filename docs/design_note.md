# Design note: Month-end Actual Cost Run

Frappe/ERPNext v15. The app is `overhead_costing`. Frappe and ERPNext are not modified: the app uses
its own DocTypes, Custom Fields on Stock Entry, and two `doc_events` on Stock Entry.

## 1. DocTypes, child tables and custom fields

| DocType | Type | Key fields |
|---|---|---|
| **Overhead Expense Type** | master, named `<type> - <abbr>` | `expense_type_name`, `company`, `expense_account`, `absorption_account`. Validated: both accounts belong to the company, are enabled ledgers, are not Stock type, and are in company currency. No account is mapped twice, so the pool cannot be counted twice. |
| **Actual Cost Run** | submittable, `ACR-.YYYY.-.#####`, track changes | header `company`, `from_date`, `to_date`, `fg_adjustment_account`, `cost_center`. Read-only `journal_entry`, totals (`total_pool`, `total_standard`, `total_difference`, `total_cost_before_overhead`, `total_allocated`, `total_cost_after_overhead`) and `allocation_ok`. |
| ACR Overhead Expense | child | `expense_type`, accounts, `standard_absorbed`, `pool_amount` (actual), `allocated_amount`, `difference` (std - actual), `status` (Over/Under-absorbed/Nil; No Standard when nothing was absorbed). This is also the Part 4 variance table. |
| ACR Production Run | child | `stock_entry` (Link), `posting_date`, `warehouse`, `item_code`, `qty`, `cost_before_overhead`, `standard_overhead`, `distribution_factor`, `allocated_overhead`, `cost_after_overhead`, `new_unit_cost`, `absorption_pct`, `fg_adjustment` (actual - std) |
| ACR Run Allocation | child (one row per run x type) | `stock_entry`, `item_code`, `expense_type`, `qty`, `allocated_amount`, `overhead_per_unit` (9 dp), `standard_amount` |
| **Standard Overhead Rate** | system records (`in_create`) | `company`, `item_code`, `expense_type`, `rate` (9 dp), `valid_from`, `source_acr`. Index on (company, item_code, valid_from). |
| Standard Cost Allocation | child of Stock Entry | `expense_type`, `absorption_account`, `rate`, `qty`, `amount` |
| Stock Entry custom fields | fixture, shown only for purpose Manufacture | `custom_standard_cost_allocation` (Table), `custom_total_standard_overhead`, `custom_standard_rate_source` (Link to ACR) |

All formulas live in `costing.py` as pure functions (allocation, rates, JE lines). The controllers only
read data and save results, which keeps the arithmetic unit-testable.

## 2. Accounts and mapping (demo company "Precision Products Ltd", perpetual inventory on)

* **8 expense accounts** under *Indirect Expenses > Factory Overheads*. The pool of a type is
  Debit - Credit on its account for the period. It is one grouped `frappe.qb` query on GL Entry
  that excludes cancelled entries, Period Closing Vouchers and the ACRs' own journals.
* **8 "<type> - Absorption" accounts** under *Indirect Expenses > Overhead Absorption* (contra-expense,
  not Stock type). Stock Entries credit them with the standard, and the true-up debits them back to zero.
* **Finished Goods** (account type *Stock*) under Stock Assets, set as the account of WH-1..WH-7.
  Raw materials use the default *Stock In Hand*.
* **Finished Goods - Overhead Adjustment**, an Asset ledger under Stock Assets that is **not** of type Stock.
* **Overheads Payable** (liability) is the credit side of the demo overhead journals.

Each Overhead Expense Type maps one expense account to one absorption account. The ACR reads the
mapping, and the Stock Entry hook reads the absorption side.

## 3. Posting "Dr Finished Goods" under perpetual inventory

The site uses **perpetual inventory** (the ERPNext v15 default). This choice matters because ERPNext
keeps every Stock-type account equal to the stock ledger value:
`JournalEntry.validate_stock_accounts` rejects a Journal Entry that touches one. A Landed Cost
Voucher can only revalue Purchase Receipts and Purchase Invoices. The design therefore posts
"Dr Finished Goods" in two different ways:

1. **On the Stock Entry (standard).** A `before_validate` hook adds, for each expense type, a row
   to the entry's standard *Additional Costs* table: account = "- Absorption", amount = rate x qty.
   ERPNext's own logic adds additional costs to the finished item's valuation, debits the Finished
   Goods **stock** account through the stock ledger, and credits each Absorption account. Cancelling
   the entry reverses all of it. This is real item valuation, so COGS sees the standard. The hook
   runs before `validate` because ERPNext computes valuation inside `validate`. It rebuilds only its
   own rows, so other additional costs such as freight are left alone.
2. **In the ACR journal (actual / true-up).** A Journal Entry cannot debit the stock account, so the
   ACR debits *Finished Goods - Overhead Adjustment*. On the balance sheet, Finished Goods = stock
   account + adjustment account. One formula per expense type covers both months:
   `Dr Absorption = standard`, `Cr Expense = actual`, `FG adjustment = actual - standard`
   (Dr if positive, Cr if negative). The FG side is gathered into one debit line and one credit line.
   Month 1 (standard 0) therefore becomes exactly the section 3.4 entry, and the worked example
   gives 1,880 / 1,880 with FG 360 Dr / 80 Cr (covered by a unit test). Posting date = ACR to-date.
   Lines with zero value are skipped, and no JE is posted if every line is zero.

Rejected alternatives: reposting submitted Stock Entries (rewrites submitted documents), Stock
Reconciliation (distorts valuation history), and turning perpetual inventory off (loses stock-to-GL
integrity).

## 4. Standard rates: where and from when

On ACR submit, formula 5 (the simple average of overhead per unit across that item's runs) creates one
**Standard Overhead Rate** per item and expense type. The rate is stored unrounded and is
`valid_from = ACR to_date + 1`. A Manufacture Stock Entry uses the rates with the latest
`valid_from <= posting date` for its company and item. That is the last submitted ACR in which the
item was produced. The entry records the source ACR in `custom_standard_rate_source`. Cancelling the
ACR deletes its rates. That cancel is blocked while a submitted Stock Entry links to it, so a posted
standard never loses its source.

**No standard yet:** the entry is saved and valued at material cost. A toast on save and an orange
banner on the form (kept on reload) say so. The next
ACR allocates its full actual overhead (standard = 0). Production is never blocked, and nothing is
lost or counted twice.

## 5. Integrity rules

* **Rounding.** Each share is computed at full precision, then rounded to currency precision. The
  per-type residue goes to the run with the largest share, so allocated = pool per type exactly.
  `allocation_ok` checks this and submit requires it. On the Stock Entry, standard = rate x qty is
  rounded per expense row, so the total can differ by paise from the unrounded rate x qty (Product B:
  27,689.06 vs 27,689.07). The ACR uses the posted amounts, and the true-up absorbs the difference.
* **Period and double-inclusion checks.** From <= To. A submitted ACR may not overlap another of the
  same company, and a Stock Entry may not appear in two submitted ACRs (one bulk query).
* **Stale data.** On submit the data is re-fetched and compared with the fetched snapshot. If entries
  or postings changed after Fetch Records, the submit is refused. The allocation is also recomputed,
  and edited results are refused. So is an empty period (no runs, no pool), which would close the month.
* **Closed periods.** A Manufacture entry cannot be submitted into a period that already has a
  submitted ACR; it would otherwise never be trued up.
* **Cancellation.** An ACR cancel cancels its JE and deletes its rates. A Stock Entry inside a
  submitted ACR cannot be cancelled: Frappe's link check follows `ACR Production Run.stock_entry`.
* **Permissions.** Buttons are whitelisted document methods that check `write` permission. Only
  Accounts Manager (and System Manager) can submit or cancel. The JE and rate records are created
  with `ignore_permissions` only after the submit permission has passed.

## 6. Assumptions

1. Month 1 = 1-31 Oct 2026 and Month 2 = 1-30 Nov 2026, in fiscal year Apr 2026 - Mar 2027. Currency is INR.
2. One raw material at 1,000/unit makes each finished good's value equal the section 5 cost. Month 2
   runs have no warehouse in the spec, so WH-1 is used.
3. A run is one submitted Manufacture entry with one finished item (ERPNext enforces this). Its cost
   before overhead = finished-good value - the entry's standard overhead. Other additional costs
   stay in the base.
4. "Overhead per unit" uses the rounded allocated amount / qty. The standard rate is the simple
   average across runs, as the spec states. It is not weighted by quantity.
5. A negative pool (net credit) is allocated like a positive one. A pool with no production base is
   rejected with an explanation, and the cost then stays in P&L.
6. Each expense type has one GL account. Cost-center-level pools are out of scope.

## 7. Weaknesses noticed

* **The true-up does not reach item valuation or COGS** (main limitation). The difference sits in the
  FG adjustment account, the stock ledger keeps the standard, and sold units carry only the standard
  into COGS. The adjustment needs a release to COGS for the sold share (written answer 2).
* **Month 2 is low volume.** 500 units against 3,546 with the same overhead gives absorption of
  847% / 414%. Capitalising it puts idle-capacity cost into inventory, which IAS 2 forbids.
  Cost is a weak driver, the simple average ignores volume, and runs 16 (M1) and B (M2) are outliers
  (written answer 4).
* A journal booked to an expense account after its ACR is submitted is missed. Lock the period with
  ERPNext's Accounting Period / *Accounts Frozen Till*. Single company currency only.
