"""Daily closes for every security the ledger has held, since its first event.

Closes are stored in ``price_history`` with ``source="yahoo_close"``, the
asset's currency, and a timestamp at midnight UTC of the trading day; a day
already stored is skipped, so the job can run every day.

Each close is stored in the units traded that day. Yahoo restates every close
before a split in post-split units, but only for the splits it knows at fetch
time, and stored rows are never refetched: :func:`unadjust_closes` multiplies
each close back by the splits after it in the same response, so rows fetched
before and after a split agree, and a past quantity times its close is right
without reading the ledger's SPLIT events.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal

from backend.db.models.asset import Asset
from backend.db.models.price_history import PriceHistory
from backend.db.models.trade_ledger import TradeEvent
from sqlalchemy import func, select
from sqlalchemy.orm import Session

CLOSE_SOURCE = "yahoo_close"

FetchCloses = Callable[[Asset, date], list[tuple[date, Decimal]]]


def unadjust_closes(rows: list[tuple[date, Decimal, Decimal]]) -> list[tuple[date, Decimal]]:
    """``(day, split-adjusted close, split ratio or 0)`` rows, oldest first, to closes in that day's units.

    A split's ratio is on its ex-date row, whose close is already post-split, so
    it applies to the closes before that day.
    """
    factor = Decimal(1)
    out: list[tuple[date, Decimal]] = []
    for day, close, split in reversed(rows):
        out.append((day, close * factor))
        if split:
            factor *= split
    out.reverse()
    return out


@dataclass
class BackfillReport:
    assets: int = 0
    closes_added: int = 0
    without_prices: list[str] = field(default_factory=list)


def backfill_closes(db: Session, fetch: FetchCloses) -> BackfillReport:
    """Store the missing daily closes of every ledger security. The caller commits."""
    report = BackfillReport()
    firsts = db.execute(
        select(TradeEvent.asset_id, func.min(TradeEvent.date))
        .where(TradeEvent.asset_id.is_not(None))
        .group_by(TradeEvent.asset_id)
    ).all()
    for asset_id, first in firsts:
        asset = db.get(Asset, asset_id)
        if asset is None:
            continue
        report.assets += 1
        earliest, last = db.execute(
            select(func.min(PriceHistory.fetched_at), func.max(PriceHistory.fetched_at)).where(
                PriceHistory.asset_id == asset_id, PriceHistory.source == CLOSE_SOURCE
            )
        ).one()
        # An older statement can extend the ledger backwards. Fill both edges
        # without overwriting or duplicating previously recorded closes.
        start = first if earliest is None or first < earliest.date() else last.date()
        closes = [(d, p) for d, p in fetch(asset, start) if last is None or d < earliest.date() or d > last.date()]
        if not closes and last is None:
            report.without_prices.append(asset.symbol)
        for day, price in closes:
            db.add(
                PriceHistory(
                    asset_id=asset_id,
                    price=price,
                    fetched_at=datetime.combine(day, time.min, tzinfo=UTC),
                    currency=(asset.currency or "")[:3] or None,
                    source=CLOSE_SOURCE,
                )
            )
            report.closes_added += 1
    return report
