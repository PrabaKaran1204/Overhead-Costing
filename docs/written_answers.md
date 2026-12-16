# Written answers (Part 5)

## 1. A Stock Entry already included in a submitted ACR is cancelled

It should not be possible to cancel it quietly. If it were, the ACR's allocation, journal and the
standard rates derived from it would keep including a run that no longer exists, and Finished Goods
would be overstated. In my design the ACR stores the entry as a Link in *ACR Production Run*, so
Frappe's own back-link check stops the cancellation and names the ACR. The correct sequence is:
cancel the ACR (its journal is reversed and its rates deleted), then cancel or amend the entry,
then re-run the ACR. ACR cancellation is in turn blocked while later Stock Entries use its rates, so
the unwinding happens in date order and stays consistent. When the period is already closed, the
better practice is to leave it closed and correct the entry in the current period.

## 2. By month end some produced units have been sold. Where should the cost difference go?

The difference should be split between the units still in stock and the units sold. The share
for units on hand stays in Finished Goods. The share for units sold goes to Cost of Goods Sold,
because their revenue is already in this period. For example, if 40% of a run has been delivered,
40% of that run's actual-minus-standard goes to COGS. If the difference is abnormal, such as
idle-capacity cost (see answer 4), all of it is expensed. In my submission the true-up goes
entirely to *Finished Goods - Overhead Adjustment*, and the stock ledger keeps the standard. This is
a known simplification. Next, I would make the ACR read each run's outward quantity from the Stock
Ledger Entries at the end of the period and post the sold share to COGS in the same journal.

## 3. How should the system behave for a zero-cost run, or a zero pool?

A **zero-cost run** gets a distribution factor of 0, so by the formula it absorbs no overhead. The
allocation still equals the pool because the other runs share it. The run is still shown, but it is
almost certainly a data error such as a missing valuation rate. Its per-unit rate of 0 would also
pull down the item's simple-average standard, so it should be investigated before submit.

A **zero pool** allocates zero to every run. No journal is posted unless standard was absorbed. In
that case the true-up reverses the whole standard (Dr Absorption, Cr Finished Goods), which is
full over-absorption. Rates of 0 are stored, so a zero standard stays separate from "no standard".

A **pool with no base** (no production, or all runs at zero cost) is rejected with an explanation.
The overhead stays in P&L as a period cost, which is correct for idle capacity.

## 4. Three things in the data or method that look unusual, risky or weak

1. **Month 2 volume collapses**: 500 units against 3,546, with the same 320,000 overhead. Actual
   overhead per unit jumps about 9x (absorption 847% / 414%). Capitalising all of it inflates
   inventory with idle-capacity cost, which IAS 2 forbids. *Fix:* absorb at most standard rate x
   actual qty, based on normal capacity, and expense the under-absorbed remainder.
2. **Outliers**: Month 1 run 16 is 11,059/unit against roughly 15,000 for its peers, and Month 2
   Product B is 6,667/unit against 14,653. A cost-based driver passes these errors into the
   allocation and next month's standard. *Fix:* warn when a run's unit cost deviates beyond a
   tolerance, and require review before submit.
3. **Method**: material cost is a poor driver for rent or manpower, and the simple average weighs a
   20-unit run like a 410-unit run. *Fix:* use quantity-weighted rates and an activity driver such
   as machine hours.
