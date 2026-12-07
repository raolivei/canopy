"""Daily closes are split-adjusted; ledger quantities are not.

Yahoo restates every close before a split in post-split units, so a close
dated before a split is ``ratio`` times too small for a quantity held on that
date. Anything valuing a past quantity at a ``yahoo_close`` row multiplies the
close by the ratios of the splits after its date (equivalently, scales the
quantity), using the ledger's SPLIT events.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from backend.db.models.trade_ledger import TradeEvent
from sqlalchemy import select
from sqlalchemy.orm import Session

CLOSE_SOURCE = "yahoo_close"

Splits = dict[int, list[tuple[date, Decimal]]]


def load_splits(db: Session, asset_ids: Iterable[int] | None = None) -> Splits:
    """SPLIT events per asset, oldest first."""
    query = select(TradeEvent.asset_id, TradeEvent.date, TradeEvent.quantity).where(TradeEvent.type == "SPLIT")
    if asset_ids is not None:
        query = query.where(TradeEvent.asset_id.in_(list(asset_ids)))
    splits: Splits = defaultdict(list)
    for asset_id, on, ratio in db.execute(query.order_by(TradeEvent.date, TradeEvent.id)).all():
        if asset_id is not None and ratio:
            splits[asset_id].append((on, Decimal(ratio)))
    return splits


def later_split_factor(splits: Splits, asset_id: int, on: date) -> Decimal:
    """The product of the asset's split ratios dated after ``on`` (1 when none)."""
    factor = Decimal(1)
    for split_on, ratio in splits.get(asset_id, ()):
        if split_on > on:
            factor *= ratio
    return factor
