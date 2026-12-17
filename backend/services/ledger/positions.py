"""Value ledger positions: quantity and cost from the ledger, times price, times the CAD rate.

Two views, as in :mod:`engine`:

* ``account`` - one row per account and security, with average cost in the
  security's currency and in CAD.
* ``tax`` - one row per security for the CRA ACB pool across non-registered
  accounts, in CAD.

Prices: for today, the asset's cached ``current_price``; for a past date, the
last ``price_history`` close on or before it. Rates: the latest Bank of Canada
observation on or before the valuation date, reported with its date (the
reporting rule in ``docs/CALCULATION_CONTRACT.md``). A missing price or rate
leaves the market value unknown; it is never guessed.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from backend.db.models.asset import Asset
from backend.db.models.price_history import PriceHistory
from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent
from backend.services.ledger.engine import Flag, LedgerResult
from backend.services.ledger.loader import CadRates, compute_ledger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

ZERO = Decimal(0)
SOURCE_LABEL = "Trade ledger"


@dataclass(frozen=True)
class Quote:
    price: Decimal
    as_of: date
    source: str  # "current" or "history"


@dataclass(frozen=True)
class Rate:
    currency: str
    rate: Decimal
    as_of: date


@dataclass
class ValuedRow:
    """One row of either view. Account fields are ``None`` in the tax view."""

    ticker: str
    name: str | None
    asset_type: str | None
    currency: str
    quantity: Decimal
    cost: Decimal | None  # in ``currency``; ``None`` in the tax view
    cost_cad: Decimal | None
    price: Decimal | None
    price_as_of: date | None
    market_value: Decimal | None  # in ``currency``
    market_value_cad: Decimal | None
    account: str | None = None
    broker: str | None = None
    account_type: str | None = None
    registered: bool | None = None
    first_acquired: date | None = None
    weight: Decimal | None = None
    flags: list[str] = field(default_factory=list)

    @property
    def average_cost(self) -> Decimal | None:
        return self.cost / self.quantity if self.cost is not None and self.quantity else None

    @property
    def average_cost_cad(self) -> Decimal | None:
        return self.cost_cad / self.quantity if self.cost_cad is not None and self.quantity else None

    @property
    def unrealized_gain(self) -> Decimal | None:
        if self.market_value is None or self.cost is None:
            return None
        return self.market_value - self.cost

    @property
    def unrealized_gain_cad(self) -> Decimal | None:
        if self.market_value_cad is None or self.cost_cad is None:
            return None
        return self.market_value_cad - self.cost_cad

    @property
    def unrealized_pct(self) -> Decimal | None:
        """Gain over cost, in CAD where both are known, else in the security's currency."""
        if self.unrealized_gain_cad is not None and self.cost_cad:
            return self.unrealized_gain_cad / self.cost_cad
        if self.unrealized_gain is not None and self.cost:
            return self.unrealized_gain / self.cost
        return None


@dataclass
class Valuation:
    view: str
    as_of: date
    rows: list[ValuedRow]
    rates: list[Rate]
    flags: tuple[Flag, ...]
    result: LedgerResult

    def _sum(self, attr: str) -> tuple[Decimal, bool]:
        values = [getattr(r, attr) for r in self.rows]
        return sum((v for v in values if v is not None), ZERO), all(v is not None for v in values)

    @property
    def totals(self) -> dict:
        market, market_complete = self._sum("market_value_cad")
        cost, cost_complete = self._sum("cost_cad")
        complete = market_complete and cost_complete
        gain = market - cost if complete else None
        return {
            "market_value_cad": market,
            "cost_cad": cost,
            "unrealized_gain_cad": gain,
            "unrealized_pct": gain / cost if gain is not None and cost else None,
            "complete": complete,
        }


def quotes(db: Session, asset_ids: list[int], on: date, *, today: date | None = None) -> dict[int, Quote]:
    """The price of each asset on ``on``: use the latest quote, preferring the live price on the same day."""
    today = today or date.today()
    found: dict[int, Quote] = {}
    if not asset_ids:
        return found
    if on >= today:
        for asset in db.execute(select(Asset).where(Asset.id.in_(asset_ids))).scalars():
            if asset.current_price is not None:
                when = asset.price_updated_at.date() if asset.price_updated_at else on
                found[asset.id] = Quote(asset.current_price, when, "current")
    end = datetime.combine(on + timedelta(days=1), time.min, tzinfo=UTC)
    needs_history = [i for i in asset_ids if i not in found or found[i].as_of < on]
    if needs_history:
        latest = (
            select(PriceHistory.asset_id, func.max(PriceHistory.fetched_at).label("at"))
            .where(PriceHistory.asset_id.in_(needs_history), PriceHistory.fetched_at < end)
            .group_by(PriceHistory.asset_id)
            .subquery()
        )
        rows = db.execute(
            select(PriceHistory.asset_id, PriceHistory.price, PriceHistory.fetched_at).join(
                latest, (PriceHistory.asset_id == latest.c.asset_id) & (PriceHistory.fetched_at == latest.c.at)
            )
        ).all()
        for asset_id, price, fetched_at in rows:
            if asset_id not in found or fetched_at.date() > found[asset_id].as_of:
                found[asset_id] = Quote(price, fetched_at.date(), "history")
    # Prices use the units traded on their quote date. Carrying an old quote
    # across a split would apply it to a different number of units.
    splits = db.execute(
        select(TradeEvent.asset_id, func.max(TradeEvent.date))
        .where(TradeEvent.asset_id.in_(asset_ids), TradeEvent.type == "SPLIT", TradeEvent.date <= on)
        .group_by(TradeEvent.asset_id)
    )
    for asset_id, split_date in splits:
        if asset_id in found and found[asset_id].as_of < split_date:
            del found[asset_id]
    return found


def value(db: Session, *, view: str = "account", as_of: date | None = None, today: date | None = None) -> Valuation:
    """Value every open ledger position (``view="account"``) or ACB pool (``view="tax"``) on ``as_of``."""
    if view not in ("account", "tax"):
        raise ValueError("view must be 'account' or 'tax'")
    today = today or date.today()
    as_of = as_of or today
    cad = CadRates(db)
    result = compute_ledger(db, through=as_of, rates=cad)

    symbols = {p.asset for p in result.positions} | {p.asset for p in result.pools}
    assets = (
        {a.symbol: a for a in db.execute(select(Asset).where(Asset.symbol.in_(symbols))).scalars()} if symbols else {}
    )
    prices = quotes(db, [a.id for a in assets.values()], as_of, today=today)
    accounts = {a.label: a for a in db.execute(select(InvestmentAccount)).scalars()}

    used_rates: dict[str, Rate] = {}

    def to_cad(amount: Decimal | None, currency: str) -> Decimal | None:
        if amount is None:
            return None
        found = cad.latest_on(currency, as_of)
        if found is None:
            return None
        if currency != "CAD":
            used_rates[currency] = Rate(currency, found[0], found[1])
        return amount * found[0]

    flags_by_key: dict[tuple[str | None, str | None], list[str]] = defaultdict(list)
    flags_by_asset: dict[str | None, list[str]] = defaultdict(list)
    for f in result.flags:
        flags_by_key[(f.account, f.asset)].append(f.code.value)
        flags_by_asset[f.asset].append(f.code.value)

    rows: list[ValuedRow] = []
    if view == "account":
        for p in result.positions:
            asset = assets.get(p.asset)
            quote = prices.get(asset.id) if asset else None
            market = p.quantity * quote.price if quote else None
            account = accounts.get(p.account.key)
            rows.append(
                ValuedRow(
                    ticker=p.asset,
                    name=asset.name if asset else None,
                    asset_type=asset.asset_type.value if asset else None,
                    currency=p.currency,
                    quantity=p.quantity,
                    cost=p.cost,
                    cost_cad=p.cost_cad,
                    price=quote.price if quote else None,
                    price_as_of=quote.as_of if quote else None,
                    market_value=market,
                    market_value_cad=to_cad(market, p.currency),
                    account=p.account.key,
                    broker=account.broker if account else None,
                    account_type=p.account.account_type,
                    registered=p.account.registered,
                    first_acquired=p.first_acquired,
                    flags=sorted(set(flags_by_key[(p.account.key, p.asset)])),
                )
            )
    else:
        for pool in result.pools:
            asset = assets.get(pool.asset)
            quote = prices.get(asset.id) if asset else None
            currency = (asset.currency or "CAD").upper() if asset else "CAD"
            market = pool.quantity * quote.price if quote else None
            rows.append(
                ValuedRow(
                    ticker=pool.asset,
                    name=asset.name if asset else None,
                    asset_type=asset.asset_type.value if asset else None,
                    currency=currency,
                    quantity=pool.quantity,
                    cost=None,
                    cost_cad=pool.acb_cad,
                    price=quote.price if quote else None,
                    price_as_of=quote.as_of if quote else None,
                    market_value=market,
                    market_value_cad=to_cad(market, currency),
                    flags=sorted(set(flags_by_asset[pool.asset])),
                )
            )

    total = sum((r.market_value_cad for r in rows if r.market_value_cad is not None), ZERO)
    for r in rows:
        r.weight = r.market_value_cad / total if r.market_value_cad is not None and total else None
    rows.sort(key=lambda r: (-(r.market_value_cad or ZERO), r.ticker, r.account or ""))
    return Valuation(
        view=view,
        as_of=as_of,
        rows=rows,
        rates=sorted(used_rates.values(), key=lambda r: r.currency),
        flags=result.flags,
        result=result,
    )
