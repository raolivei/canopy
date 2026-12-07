"""Daily closes for every security the ledger has held, since its first event.

Closes are stored in ``price_history`` with ``source="yahoo_close"``, the
asset's currency, and a timestamp at midnight UTC of the trading day; a day
already stored is skipped, so the job can run every day. Yahoo closes are
split-adjusted, which the net-worth timeline accounts for.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal

from backend.db.models.asset import Asset
from backend.db.models.price_history import PriceHistory
from backend.db.models.trade_ledger import TradeEvent
from backend.services.ledger.splits import CLOSE_SOURCE
from sqlalchemy import func, select
from sqlalchemy.orm import Session

FetchCloses = Callable[[Asset, date], list[tuple[date, Decimal]]]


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
        last = db.execute(
            select(func.max(PriceHistory.fetched_at)).where(
                PriceHistory.asset_id == asset_id, PriceHistory.source == CLOSE_SOURCE
            )
        ).scalar_one()
        start = last.date() if last is not None else first
        closes = [(d, p) for d, p in fetch(asset, start) if last is None or d > last.date()]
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
