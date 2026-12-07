# Trade ledger

The trade ledger records investment events (buys, sells, dividends, transfers,
splits) for every investment account, whatever the broker, and computes
average cost from them. It replaces cost derived from statement lots (#155).

- Tables: `investment_accounts`, `trade_events` (migration `20261206_0018`).
- Engine: `backend/services/ledger/engine.py`. Its rules are defined by
  `backend/tests/test_ledger_engine.py`, whose expected values are worked out by hand.
- Import: `backend/services/ledger/csv_import.py`, served by `/v1/ledger`.
- Example: [`examples/trades.csv`](../examples/trades.csv) (synthetic).

## Canonical CSV

One row per event. Headers are matched case-insensitively and unknown columns
are ignored with a warning. Required columns: `date`, `account`, `type`,
`currency`.

| Column | Meaning |
|---|---|
| `date` | Trade date, `YYYY-MM-DD`. |
| `account` | Your label for the account, e.g. `TFSA-1`. Up to 100 characters. Use labels, not account numbers. |
| `broker` | Where the account is held. Needed once for a new account. |
| `account_type` | `tfsa`, `rrsp`, `fhsa`, `resp`, `rrif`, `lira` or `non_registered` (`taxable` and `non-registered` are accepted). Needed once for a new account. |
| `type` | `BUY`, `SELL`, `DIV`, `FEE`, `TRANSFER_IN`, `TRANSFER_OUT`, `SPLIT`, `DEPOSIT`, `WITHDRAW`. |
| `ticker` | The security, with its market suffix: `XYZ.TO`, `SAMP3.SA`, `TOKEN`. Canadian listings need theirs (`.TO`, `.V`, `.NE`, `.CN`): Wealthsimple and Questrade record them that way, and the ACB pool is per symbol. A new CAD security without one gets a warning. |
| `quantity` | Units, above zero. For `SPLIT`, the ratio of new to old units (`2` for 2-for-1, `0.1` for 1-for-10). |
| `price` | Price per unit in `currency`, before fees. |
| `amount` | Cash amount for `DIV`, `FEE`, `DEPOSIT`, `WITHDRAW`. On a `BUY` or `SELL` it is only checked against `quantity x price ± fees` (a warning if it differs). |
| `currency` | ISO code of the row's amounts. Any currency, e.g. `CAD`, `USD`, `BRL`. |
| `fees` | Commission in `currency`. Default `0`. |
| `fx_rate` | CAD per one unit of `currency`, when the broker states it. Leave it empty to use the Bank of Canada rate. |
| `transfer_id` | Joins the two legs of an in-kind transfer. |
| `settlement_date` | Decides the tax year of a sale. Defaults to `date`. |
| `ref` | The broker's own transaction ID, if it has one. Makes re-imports exact. |
| `asset_type` | For a new security: `stock`, `etf`, `crypto`, `bond`, `other`. Default `stock`. |
| `notes` | Free text. |

### What each type needs

| Type | ticker | quantity | price | amount | Effect |
|---|---|---|---|---|---|
| `BUY` | yes | yes | yes | | Adds units at `quantity x price + fees`. |
| `SELL` | yes | yes | yes | | Removes units at average cost. Proceeds are `quantity x price - fees`. |
| `DIV` | yes | | | yes | Income only. A reinvested dividend is a `DIV` row plus a `BUY` row. |
| `TRANSFER_OUT` | yes | yes | optional | | One leg of an in-kind transfer. `price` matters only between registered and taxable accounts (below). |
| `TRANSFER_IN` | yes | yes | optional | | The other leg. Without a matching `TRANSFER_OUT`, its `price` is the cost per unit. |
| `SPLIT` | yes | ratio | | | Changes units, not cost. `account` is ignored: one row applies to the security in every account. |
| `FEE`, `DEPOSIT`, `WITHDRAW` | | | | yes | Cash only; no effect on cost. |

A `BUY`, `SELL` or transfer row must be in the security's currency, which is
set by the first row that creates it. A `DIV` can be in another currency.

### Preview and commit

- `POST /v1/ledger/import/preview` checks the file and writes nothing to the
  ledger. Each row comes back as `new`, `duplicate` or `error`, with messages.
- `POST /v1/ledger/import/commit` writes the new rows as one batch. A file with
  any error is refused with 422 and the same report, so the ledger never holds
  part of a file.
- Accounts and securities that don't exist yet are created on commit. A
  security can't reuse the symbol of a balance-based account asset.

### Re-importing

Every row gets a `source_ref`, unique within the `csv` source. With `ref`, it is
derived from the account and the `ref`. Without `ref`, it is a hash of the
row's values (not `notes` or the account attributes) plus the number of
identical rows before it in the same file. So:

- importing the same file twice adds nothing;
- two identical rows in one file (two fills at the same price) are two events;
- a file that overlaps an earlier one only adds the rows that are new.

Limitation: a corrected row (a different price, say) is a new row, and is
imported next to the old one. Use `ref` where the broker provides one.

## Other ways in

### Wealthsimple statements

Importing Wealthsimple monthly statements (`/v1/wealthsimple-import`) writes
every investment-account row to the ledger, keyed by the statement row, so
re-importing never duplicates:

- `BUY` and `SELL` use the trade date, with the cash date as `settlement_date`.
  Fees are the difference between the cash paid or received and
  `quantity x price`; a difference below zero is cent rounding and counts as
  no fee.
- A trade whose description has an FX rate and whose cash is in CAD is a
  US-listed trade: it is recorded in USD at that rate, so its CAD cost is the
  CAD actually paid.
- Tickers are recorded with their market suffix: a CAD trade of `XEQT` is
  `XEQT.TO`, so it shares one ACB pool with the same security from a CSV or
  Questrade.
- In-kind moves between two Wealthsimple accounts pair on security, units and
  date. A move to or from another broker stays unmatched and is flagged.
- Dividends, contributions and transfers in, withdrawals and transfers out,
  and account fees are recorded. Interest, withholding tax and promotions are
  not.
- Each account becomes `Wealthsimple <label>`. TFSA, FHSA and RRSP accounts
  are registered; Crypto and Emerging are assumed taxable, and the import says
  so for Emerging. Correct a type with `PATCH /v1/ledger/accounts/{id}`.
- Statements imported before the ledger existed fill it when imported again.

### Questrade

The Questrade API gives positions, not trades. On sync, each position the
ledger doesn't hold yet becomes one `TRANSFER_IN` at Questrade's average entry
price, dated that day, in the symbol's listing currency. After that the
ledger is never changed from a snapshot: when quantities differ, the sync
reports it and the missing trades go in through the CSV.

In a taxable account that opening row is an estimate for the tax view: its
date is the sync day and a USD holding converts at that day's rate. The sync
says so; replace it with the real trades for an exact ACB.

### CoinStats (crypto)

With `COINSTATS_API_KEY` set, `POST /v1/integrations/coinstats/sync` reads the
holdings of every CoinStats portfolio (each connected exchange or wallet) and,
like Questrade, writes each holding the ledger lacks as one opening
`TRANSFER_IN` in a taxable account `CoinStats <portfolio>`:

- at CoinStats' all-time average buy price, in USD, dated the sync day;
- for a coin already recorded in CAD (bought at a Canadian broker), converted
  at that day's Bank of Canada USDCAD rate, and the sync says so;
- with no price, flagged as missing cost, when CoinStats has no average.

Later syncs report quantity differences and never rewrite the ledger.
CoinStats transactions are not imported yet: which transaction types are
trades is checked first with the spike,
`python -m backend.services.integrations.coinstats.spike`, which prints field
names and types only.

A portfolio that is also imported from statements (a broker's crypto account
linked in CoinStats) would count twice: list its name in
`COINSTATS_EXCLUDE_PORTFOLIOS`. A sync costs 5 credits plus 8 per page of
coins (about 20 to 50 a day; the free tier has 20,000 a month).

### By hand

- `POST /v1/ledger/events` takes one event with the same fields and rules as a
  CSV row. Entering the same event twice records it twice.
- `PATCH /v1/ledger/events/{id}` fixes `price`, `fees`, `fx_rate_to_cad`,
  `transfer_id`, `settlement_date` or `notes`: usually what a flag asks for.
- `DELETE /v1/ledger/events/{id}` removes manual and CSV events. Broker events
  would come back on the next import, so they are corrected instead.

## Reading the ledger

- `GET /v1/portfolio/positions?view=account|tax&as_of=YYYY-MM-DD` values every
  holding (account view) or ACB pool (tax view): quantity, average cost and
  cost in the security's currency and in CAD, price, market value, unrealized
  gain and %, weight and flags.
  - Today uses each asset's latest fetched price. A past date uses that day's
    ledger and the last stored close on or before it.
  - Market values convert at the latest Bank of Canada rate on or before the
    date; the rates used are listed with their dates.
  - A missing price or rate leaves that market value unknown, and the totals
    report `complete: false`.
- `GET /v1/portfolio/realized?view=account|tax&year=` lists sales and their
  gains, with the CAD total per tax year.
- `GET /v1/portfolio/income?year=` lists dividends.

## Prices and the daily job

`python -m backend.jobs.daily` runs once a day (a Kubernetes CronJob on the API
image). Each step runs on its own; any failure makes the job exit 1.

1. **Rates:** Bank of Canada observations for USD and every other currency in
   the ledger, from a week before the newest cached rate (or the first event).
2. **CoinStats:** the holdings sync, skipped when `COINSTATS_API_KEY` is unset.
   It runs before prices so a newly synced coin is priced the same day.
3. **Prices:** each ledger security's current quote, stored in `price_history`
   with its currency and `source="yahoo"`, then the daily closes from Yahoo
   since its first event, resuming after the last stored close
   (`source="yahoo_close"`). Securities Yahoo has no prices for are reported.

Yahoo restates closes before a split in post-split units, but stored closes
are never refetched. The job therefore stores each close in the units traded
that day, undoing the adjustment with the splits in the same Yahoo response,
so closes fetched before and after a split agree. Record splits in the ledger
too: they change the quantities.

## Bank of Canada rates

- A rate given in `fx_rate` is stored with the event and always wins.
- Otherwise the Bank of Canada `FX{CCY}CAD` observation is used: on the trade
  date, or the latest one in the 7 days before it (weekends and holidays).
  It is looked up when the ledger is read, not frozen at import, so rates
  fetched later fix events imported earlier.
- On import, missing rates are fetched into the shared `fx_rates` cache, with
  one request per currency.
- The Bank of Canada series start on 2017-01-03. Older non-CAD rows need
  `fx_rate`.
- There is no fallback rate. Without a rate, the row's CAD values are unknown
  and the ledger flags it.

## Two views of cost

**Performance, per account.** Weighted-average cost per account and security,
fees included, in the security's currency and in CAD. A sale uses only its own
account's average. A transfer moves the units with their cost and first
acquisition date to the receiving account.

**Tax: the adjusted cost base (ACB).** One pool per security across all
`non_registered` accounts, in CAD, converted at each trade's rate. Registered
accounts never enter the pool. Gains are grouped by the tax year of the
settlement date. This is an estimate to check against your records, not a
filed figure (see `docs/CALCULATION_CONTRACT.md`).

Moves between the two:

- **Taxable to registered, in kind.** A deemed sale at fair market value on the
  `TRANSFER_OUT` date: a gain counts, and a loss is denied.
- **Registered to taxable.** The units enter the pool at fair market value.

For both, the fair market value per unit is the `price` on the `TRANSFER_IN`
row, or else on the `TRANSFER_OUT` row. Without either, the gain or ACB is
unknown and flagged.

### Same-day order

Events on one day are applied in this order, so the result doesn't depend on
the order they were imported in:

1. Splits. A split is applied before trades on the same date, so date a split
   on its ex-date.
2. Matched transfer pairs, on the earlier leg's date.
3. Acquisitions: `BUY` and unmatched `TRANSFER_IN`.
4. Disposals: `SELL` and unmatched `TRANSFER_OUT`.
5. Cash: `DIV`, `FEE`, `DEPOSIT`, `WITHDRAW`.

## Flags

The engine flags what it can't decide. It never guesses; an unknown cost stays
unknown and is never treated as zero.

| Flag | When |
|---|---|
| `missing_cost_basis` | Units arrived with no known cost (a `TRANSFER_IN` with no matching leg and no price). |
| `missing_fx_rate` | A non-CAD event has no rate, so its CAD values are unknown. |
| `unmatched_transfer` | A transfer leg has no other leg. |
| `duplicate_transfer` | More than one leg on a side of the same `transfer_id` and security. |
| `transfer_quantity_mismatch` | The two legs have different quantities. |
| `sold_more_than_held` | A sale or transfer out is larger than the holding. |
| `currency_mismatch` | A trade isn't in the currency the holding is in. |
| `registered_transfer` | A move between registered and taxable accounts, applied as above: review it. |
| `possible_superficial_loss` | A loss with a purchase of the same security within 30 days either side and units still held 30 days after. The loss is not denied, only flagged. |
| `invalid_event` | A row the engine can't apply. |

## Limitations

- No return of capital, reinvested capital gains distributions, or other
  notional distributions that change ACB.
- No foreign withholding tax.
- Superficial losses are flagged, not adjusted.
- Brazilian fixed income (CDB, Tesouro) stays balance-based.
