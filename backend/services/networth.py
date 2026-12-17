"""The canonical net-worth timeline (``docs/CALCULATION_CONTRACT.md``, "Net worth over time").

For each date (month ends by default, and today):

* **Investments** - ledger holdings on that date x the last stored close on or
  before it, converted to CAD at the latest Bank of Canada rate on or before
  it. Holdings come from replaying ledger quantities (buys, sells, transfers,
  splits). Stored closes are in each day's own units (see
  :mod:`backend.services.price_backfill`). A holding with no price is not
  valued: it is listed as unpriced, never counted at cost.
* **Investment account balances** - the latest balance of each investment
  account asset. For an asset linked to a ledger account (a broker statement)
  that balance is the uninvested cash, added to the holdings; for one that is
  not, it is the whole account's value.
* **Cash** - bank balances, carried forward from their latest observation and
  marked stale after :data:`STALE_DAYS`.
* **Debt** - liability balances, carried forward the same way, subtracted.

Balances in a currency without a Bank of Canada rate stay unconverted and
make the point incomplete. Nothing falls back to a guessed rate.
"""

from __future__ import annotations

import calendar
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from backend.db.models.account_balance_history import AccountBalanceHistory
from backend.db.models.asset import Asset, AssetType
from backend.db.models.liability import Liability, LiabilityBalanceHistory
from backend.db.models.price_history import PriceHistory
from backend.services.ledger.engine import QUANTITY_EPSILON, EventType, quantity_history
from backend.services.ledger.loader import CadRates, load_events
from sqlalchemy import select
from sqlalchemy.orm import Session

ZERO = Decimal(0)
STALE_DAYS = 45
CASH_TYPES = {AssetType.BANK_ACCOUNT, AssetType.BANK_CHECKING, AssetType.BANK_SAVINGS, AssetType.CASH}


@dataclass
class TimelinePoint:
    date: date
    investments: Decimal = ZERO  # priced holdings + investment account balances, CAD
    holdings: Decimal = ZERO  # priced ledger holdings only, CAD
    cash: Decimal = ZERO
    debt: Decimal = ZERO
    unpriced: list[str] = field(default_factory=list)  # tickers held but not valued
    unconverted: dict[str, Decimal] = field(default_factory=dict)  # currency -> amount left out
    stale_accounts: int = 0

    @property
    def net_worth(self) -> Decimal:
        return self.investments + self.cash - self.debt

    @property
    def complete(self) -> bool:
        return not self.unpriced and not self.unconverted


def month_ends(start: date, end: date) -> list[date]:
    """Every month end from ``start``'s month through ``end``, plus ``end`` itself."""
    points: list[date] = []
    year, month = start.year, start.month
    while True:
        last = date(year, month, calendar.monthrange(year, month)[1])
        if last >= end:
            break
        points.append(last)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    points.append(end)
    return points


class _Series:
    """Values by date for one key, read as of a date (latest on or before it)."""

    def __init__(self) -> None:
        self.dates: list[date] = []
        self.values: list = []

    def add(self, on: date, value) -> None:
        i = bisect_right(self.dates, on)
        if i and self.dates[i - 1] == on:
            self.values[i - 1] = value
        else:
            self.dates.insert(i, on)
            self.values.insert(i, value)

    def at(self, on: date):
        i = bisect_right(self.dates, on) - 1
        return (self.dates[i], self.values[i]) if i >= 0 else None


def timeline(db: Session, *, dates: list[date] | None = None, today: date | None = None) -> list[TimelinePoint]:
    today = today or date.today()
    rates = CadRates(db)

    # -- balances -------------------------------------------------------------------
    assets = {a.id: a for a in db.execute(select(Asset)).scalars()}
    balances: dict[tuple[int, str], _Series] = defaultdict(_Series)
    for asset_id, on, balance, currency in db.execute(
        select(
            AccountBalanceHistory.asset_id,
            AccountBalanceHistory.as_of_date,
            AccountBalanceHistory.balance,
            AccountBalanceHistory.currency,
        )
    ).all():
        if on is not None and balance is not None:
            balances[(asset_id, (currency or "CAD").upper())].add(on, Decimal(balance))
    debts: dict[int, _Series] = defaultdict(_Series)
    debt_currency: dict[int, str] = {}
    for liability_id, recorded_at, balance, currency in db.execute(
        select(
            LiabilityBalanceHistory.liability_id,
            LiabilityBalanceHistory.recorded_at,
            LiabilityBalanceHistory.balance,
            Liability.currency,
        ).join(Liability, Liability.id == LiabilityBalanceHistory.liability_id)
    ).all():
        if recorded_at is not None and balance is not None:
            debts[liability_id].add(
                recorded_at.date() if hasattr(recorded_at, "date") else recorded_at, Decimal(balance)
            )
            debt_currency[liability_id] = (currency or "CAD").upper()

    # -- ledger quantities -------------------------------------------------------------
    events = load_events(db, rates=rates, through=max(dates) if dates else today)
    by_symbol = {asset.symbol: asset.id for asset in assets.values()}
    holdings: dict[int, _Series] = defaultdict(_Series)
    splits: dict[int, _Series] = defaultdict(_Series)
    for symbol, changes in quantity_history(events).items():
        for day, units in changes:
            holdings[by_symbol[symbol]].add(day, units)
    for event in events:
        if event.type == EventType.SPLIT and event.asset:
            splits[by_symbol[event.asset]].add(event.date, True)

    # -- prices -------------------------------------------------------------------------
    held_ids = list(holdings)
    prices: dict[int, _Series] = defaultdict(_Series)
    if held_ids:
        for asset_id, fetched_at, price in db.execute(
            select(PriceHistory.asset_id, PriceHistory.fetched_at, PriceHistory.price)
            .where(PriceHistory.asset_id.in_(held_ids))
            .order_by(PriceHistory.fetched_at)
        ).all():
            prices[asset_id].add(fetched_at.date(), Decimal(price))
        for asset_id in held_ids:
            asset = assets.get(asset_id)
            if asset is not None and asset.current_price is not None and asset.price_updated_at is not None:
                prices[asset_id].add(asset.price_updated_at.date(), Decimal(asset.current_price))

    if dates is None:
        starts = [d for s in balances.values() for d in s.dates[:1]] + [d for s in debts.values() for d in s.dates[:1]]
        starts += [events[0].date] if events else []
        if not starts:
            return []
        dates = month_ends(min(starts), today)

    def to_cad(amount: Decimal, currency: str, on: date, point: TimelinePoint) -> Decimal | None:
        found = rates.latest_on(currency, on)
        if found is None:
            point.unconverted[currency] = point.unconverted.get(currency, ZERO) + amount
            return None
        return amount * found[0]

    points: list[TimelinePoint] = []
    for on in sorted(dates):
        point = TimelinePoint(date=on)
        for asset_id, changes in holdings.items():
            held = changes.at(on)
            if held is None or held[1] <= QUANTITY_EPSILON:
                continue
            quantity = held[1]
            last_split = splits[asset_id].at(on) if asset_id in splits else None
            asset = assets.get(asset_id)
            quote = prices[asset_id].at(on) if asset_id in prices else None
            if asset is None or quote is None or (last_split and quote[0] < last_split[0]):
                point.unpriced.append(asset.symbol if asset else str(asset_id))
                continue
            value = to_cad(quantity * quote[1], (asset.currency or "CAD").upper(), on, point)
            if value is not None:
                point.holdings += value
        point.investments = point.holdings

        for (asset_id, currency), series in balances.items():
            found = series.at(on)
            asset = assets.get(asset_id)
            if found is None or asset is None or asset.is_liability:
                continue
            seen_on, balance = found
            value = to_cad(balance, currency, on, point)
            if (on - seen_on).days > STALE_DAYS:
                point.stale_accounts += 1
            if value is None:
                continue
            if asset.asset_type in CASH_TYPES:
                point.cash += value
            else:
                point.investments += value  # linked: uninvested cash; unlinked: the account's value

        for liability_id, series in debts.items():
            found = series.at(on)
            if found is None:
                continue
            seen_on, balance = found
            if (on - seen_on).days > STALE_DAYS:
                point.stale_accounts += 1
            value = to_cad(balance, debt_currency[liability_id], on, point)
            if value is not None:
                point.debt += value
        point.unpriced.sort()
        points.append(point)
    return points
