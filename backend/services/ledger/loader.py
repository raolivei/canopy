"""Read the trade ledger from the database into the engine.

A CAD rate given in the import file is stored on the event and wins. For any
other non-CAD event the Bank of Canada rate is looked up here, at read time,
from the ``fx_rates`` cache: the observation on the trade date, or the most
recent one before it within :data:`FX_LOOKBACK_DAYS` (weekends and holidays).
Nothing is frozen at import, so backfilling rates later fixes old events.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date
from decimal import Decimal

from backend.db.models.asset import Asset
from backend.db.models.fx_rate import FxRate
from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent
from backend.services import fx
from backend.services.ledger.engine import Account, EventType, LedgerEvent, LedgerResult, compute
from sqlalchemy import select
from sqlalchemy.orm import Session

FX_LOOKBACK_DAYS = 7
"""How far back a rate may come from: covers weekends and holiday runs, not missing series."""


class CadRates:
    """Bank of Canada ``{CCY}CAD`` rates from the cache, each currency read once."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._series: dict[str, tuple[list[date], list[Decimal]]] = {}

    def _load(self, currency: str) -> tuple[list[date], list[Decimal]]:
        if currency not in self._series:
            try:
                pair = fx.cad_pair(currency)
            except ValueError:
                self._series[currency] = ([], [])
            else:
                rows = self._db.execute(
                    select(FxRate.as_of_date, FxRate.rate).where(FxRate.pair == pair).order_by(FxRate.as_of_date)
                ).all()
                self._series[currency] = ([d for d, _ in rows], [r for _, r in rows])
        return self._series[currency]

    def rate_on(self, currency: str, on: date) -> tuple[Decimal, date] | None:
        """The rate for ``on`` and the date it was observed, or ``None`` when there is none close enough."""
        if currency == "CAD":
            return Decimal(1), on
        dates, rates = self._load(currency)
        i = bisect_right(dates, on) - 1
        if i < 0 or (on - dates[i]).days > FX_LOOKBACK_DAYS:
            return None
        return rates[i], dates[i]

    def latest_on(self, currency: str, on: date) -> tuple[Decimal, date] | None:
        """The most recent rate on or before ``on``, however old, with its date (for valuations)."""
        if currency == "CAD":
            return Decimal(1), on
        dates, rates = self._load(currency)
        i = bisect_right(dates, on) - 1
        return (rates[i], dates[i]) if i >= 0 else None


def load_events(db: Session, *, rates: CadRates | None = None, through: date | None = None) -> list[LedgerEvent]:
    """Every ledger event (up to ``through``, inclusive) as engine input, with CAD rates filled in."""
    rates = rates or CadRates(db)
    stmt = (
        select(TradeEvent, InvestmentAccount.label, InvestmentAccount.account_type, Asset.symbol)
        .outerjoin(InvestmentAccount, InvestmentAccount.id == TradeEvent.account_id)
        .outerjoin(Asset, Asset.id == TradeEvent.asset_id)
        .order_by(TradeEvent.date, TradeEvent.id)
    )
    if through is not None:
        stmt = stmt.where(TradeEvent.date <= through)
    rows = db.execute(stmt).all()
    events = []
    for event, label, account_type, symbol in rows:
        rate = event.fx_rate_to_cad
        if rate is None and event.currency != "CAD":
            found = rates.rate_on(event.currency, event.date)
            rate = found[0] if found else None
        events.append(
            LedgerEvent(
                id=event.id,
                date=event.date,
                type=EventType(event.type),
                currency=event.currency,
                account=Account(key=label, account_type=account_type) if label else None,
                asset=symbol,
                quantity=event.quantity,
                price=event.price,
                amount=event.amount,
                fees=event.fees if event.fees is not None else Decimal(0),
                fx_rate_to_cad=rate,
                transfer_id=event.transfer_id,
                settlement_date=event.settlement_date,
            )
        )
    return events


def compute_ledger(db: Session, *, through: date | None = None, rates: CadRates | None = None) -> LedgerResult:
    """Positions, both cost views, realized gains and flags for the ledger (up to ``through``)."""
    return compute(load_events(db, rates=rates, through=through))
