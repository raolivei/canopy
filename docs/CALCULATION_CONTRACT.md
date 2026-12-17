# Canopy calculation contract

Status: in force for cash flow and budgets; adopted incrementally by reports,
exports and assistant tools. Implementation: `backend/services/calculation/`.

Every money figure Canopy shows, exports or lets the assistant quote must come
from this contract, so the same period and filters yield the same numbers
everywhere.

## Amounts and flow kind

- `Transaction.type` decides the flow kind. `income` and `expense` are cash
  flow; `transfer`, `buy` and `sell` are excluded, never silently folded in.
- The sign of `amount` is not trusted: importers disagree (Monarch keeps
  signed amounts, CSV stores absolute values). Consumers use `abs(amount)`.
- Unknown types are excluded and should be surfaced in review tooling.

## Calendar periods

- Periods are calendar months, quarters and years. Nothing approximates a
  month as 30 days.
- Every range is half-open: `start <= date < end_exclusive`. The last day of a
  month belongs to that month whatever time of day the row carries.
- Trend windows are "the N calendar months ending with the reference month"
  (`months_back`). Missing months are zero-filled so charts keep their axis.
- Comparisons use the immediately preceding period of the same kind
  (`prior_period_bounds`).
- Boundaries are evaluated in the clock the rows were stored in. Importers
  write date-only values, so this is the transaction's calendar date.
  Timezone-aware boundaries are a known limitation, not a hidden conversion.

## Money arithmetic

- Aggregate in SQL (`monthly_flows`) and in `Decimal`; quantize to cents
  (`ROUND_HALF_UP`) only at the reporting boundary.
- API responses serialize money through `backend/models/money.py:Money` as a
  2-decimal JSON number. Ratios (percentages, savings rate) are floats.
- Totals are kept per original currency first (`CurrencyFlow` per currency).

## Reporting currency and FX

- Converting to a reporting currency (`to_reporting`) is an explicit step that
  records provenance: pair, rate, observation date and source for every
  converted currency.
- The rate is the Bank of Canada observation in effect on the period's `as_of`
  date (month end for monthly buckets), falling back to the latest prior
  observation and recording *that* date.
- Missing rate or unsupported currency: the amount stays in `unconverted` and
  `fx_complete` is `false`. There is no fallback rate on the backend. The
  frontend display fallback used for portfolio views must never be reused for
  ledger totals or tax figures.
- Reporting conversions are for Wallet display and analysis. Tax conversions
  require the CRA-prescribed rate for the relevant date and are a separate,
  evidenced step in the Tax workspace.

## Exchange records

- The Exchange ledger (`exchanges` table, `/v1/exchange`) is the one place that
  stores currencies beyond CAD/USD. Each row keeps both legs in their original
  currency; nothing is converted to a reporting currency.
- Exchanges never create transactions, so they are invisible to cash flow,
  budgets and net worth.
- `from_amount` is the total that left the source balance, fees included;
  `fee_amount` is a breakdown of that total, not an extra cost. Importers must
  follow the same rule.
- The effective rate is always `to_amount / from_amount` (an all-in rate, so
  the spread against the reference already contains the fee); a provider's
  quoted rate is stored for reference only.
- Only CAD↔USD exchanges get a benchmark: the Bank of Canada USDCAD observation
  on the exchange date, or the latest one in the 10 days before it. Other
  pairs report no benchmark. There is no fallback rate.

## Accounts and balances

Implementation: `backend/api/accounts.py` (`/v1/accounts`).

- A liability's balance is the amount owed, so it is positive. A negative card
  balance is a credit balance: the card was overpaid. Net cash is cash minus
  the amounts owed.
- `balance_as_of` is the date the balance shown was true:
  - cash accounts: the `account_balance_history` row, in the account's own
    currency, that supplied the balance;
  - cards, lines of credit and loans: the newest `liability_balance_history`
    snapshot, but only when it holds the balance shown;
  - manual entries and live syncs (Wise): when the balance was written.

  Anything else has no known date. `updated_at` (from `balance_updated_at`) is
  the import time and is never used as the as-of date.
- Freshness is `stale` when `balance_as_of` is more than 45 days old (statements
  are monthly), `unknown` without a date, and `current` otherwise.
- Utilization is `max(balance, 0) / credit_limit`, defined only when the limit
  is above zero. It is not capped: 1.1 means 10 % over the limit. Available
  credit is `credit_limit - balance`, from the same balance.
- A total utilization adds the balances and limits of the cards that have a
  limit, inside the selected currency view. Combined views convert both with
  the same USDCAD rate as the other totals.
- Liability history rows have no currency column; they are in the liability's
  currency.
- An account's transactions are the rows whose `account` equals the account's
  name exactly.

## Known limitations

- No refund, hidden, pending or split markers in the transaction model; every
  stored row counts once (W2 adds these).
- Budgets have no currency column and are treated as CAD; non-CAD spend is
  converted with provenance when a rate exists, otherwise reported as
  unconverted.
- Quarterly budget periods are not modelled yet (#116).
- Transactions link to accounts by name. The Wealthsimple importer renames an
  account when its statement label changes, so older transactions under the
  previous name stop matching it (#120).

## Tests that define the contract

`backend/tests/test_calculation_*.py`: month/quarter/year bounds including
Jan 31 → Feb, leap February and Dec → Jan; `months_back` and clamping;
classification by type; CAD-only, CAD+USD with and without a rate;
last-day-of-month inclusion; transfer exclusion; per-currency separation;
category grouping.

`backend/tests/test_accounts_api.py`: balance dates for each source, the
freshness boundary, utilization when overpaid, over the limit and without a
limit, account history, and transactions matched on the exact account name.
