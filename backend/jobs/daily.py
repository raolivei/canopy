"""The daily job: rates, CoinStats, prices. Run as ``python -m backend.jobs.daily``.

Each step runs on its own; one failing doesn't stop the others, and the job
exits non-zero if any failed, so the CronJob shows it. The log has counts and
step names only: no amounts, symbols with quantities, or keys.

1. Bank of Canada rates for every currency in the ledger, plus USD.
2. CoinStats holdings, when ``COINSTATS_API_KEY`` is set (before prices, so a
   newly synced coin is priced the same day).
3. Current prices for every ledger security, and the daily closes missing
   since each one's first event.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.db.models.asset import Asset
from backend.db.models.fx_rate import FxRate
from backend.db.models.trade_ledger import TradeEvent
from backend.services import fx
from backend.services.ledger.csv_import import BOC_FX_START

logger = logging.getLogger("canopy.jobs.daily")


def refresh_rates(db: Session, *, today: date, http_get=None) -> str:
    currencies = {"USD"} | {c for c in db.execute(select(TradeEvent.currency).distinct()).scalars() if c and c != "CAD"}
    first = db.execute(select(func.min(TradeEvent.date))).scalar_one() or today - timedelta(days=30)
    start = max(first, BOC_FX_START)
    fetched = 0
    for currency in sorted(currencies):
        try:
            pair = fx.cad_pair(currency)
        except ValueError:
            continue
        cached = db.execute(select(func.max(FxRate.as_of_date)).where(FxRate.pair == pair)).scalar_one()
        since = max(start, cached - timedelta(days=7)) if cached else start
        fetched += fx.backfill_rates(db, start_date=since, end_date=today, pair=pair, http_get=http_get) or 0
    db.commit()
    return f"{len(currencies)} currencies, {fetched} rates stored"


def refresh_prices(db: Session, *, fetcher=None) -> str:
    from backend.services.price_backfill import backfill_closes

    if fetcher is None:
        from backend.services.price_fetcher import PriceFetcher

        fetcher = PriceFetcher(db)
    ids = db.execute(select(TradeEvent.asset_id).where(TradeEvent.asset_id.is_not(None)).distinct()).scalars().all()
    updated = sum(1 for asset_id in ids if (asset := db.get(Asset, asset_id)) and fetcher.update_asset_price(asset))
    report = backfill_closes(db, fetcher.fetch_daily_closes)
    db.commit()
    return (
        f"{updated}/{len(ids)} current prices, {report.closes_added} closes, {len(report.without_prices)} without any"
    )


def sync_coinstats_step(db: Session, *, today: date, client=None) -> str:
    from backend.services.integrations.coinstats.client import CoinStatsClient
    from backend.services.integrations.coinstats.sync import parse_exclusions, sync_coinstats

    settings = get_settings()
    key = (settings.coinstats_api_key or "").strip()
    if not key and client is None:
        return "skipped (no key)"
    report = sync_coinstats(
        db,
        client or CoinStatsClient(api_key=key),
        on=today,
        exclude=parse_exclusions(settings.coinstats_exclude_portfolios),
    )
    db.commit()
    return f"{len(report.portfolios)} portfolios, {report.events_added} new positions, {len(report.warnings)} warnings"


def run(db: Session, steps: list[tuple[str, Callable[[], str]]]) -> int:
    failures = 0
    for name, step in steps:
        try:
            logger.info("%s: %s", name, step())
        except Exception as exc:  # noqa: BLE001 - every step runs; the exit code reports failures
            db.rollback()
            failures += 1
            logger.error("%s failed: %s", name, type(exc).__name__)
    return 1 if failures else 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    from backend.db.session import SessionLocal

    today = date.today()
    with SessionLocal() as db:
        return run(
            db,
            [
                ("rates", lambda: refresh_rates(db, today=today)),
                ("coinstats", lambda: sync_coinstats_step(db, today=today)),
                ("prices", lambda: refresh_prices(db)),
            ],
        )


if __name__ == "__main__":
    sys.exit(main())
