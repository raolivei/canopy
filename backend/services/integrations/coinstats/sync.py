"""Bring CoinStats holdings into the trade ledger.

CoinStats gives holdings per portfolio (an exchange or wallet connected in
the CoinStats app) with the all-time average buy price in USD. As with
Questrade, a holding the ledger doesn't have yet becomes one opening
``TRANSFER_IN`` at that average, dated the day of the sync, in an account
``CoinStats <portfolio>`` (taxable). Later syncs never rewrite the ledger from
a snapshot; they report quantity differences.

A security already recorded in CAD (crypto bought at a Canadian broker) gets
the USD average converted at the Bank of Canada USDCAD rate of the sync day,
and the sync says so.

CoinStats transactions are not imported: which transaction types are trades
is not documented, and the spike (``python -m
backend.services.integrations.coinstats.spike``) checks that against a real
account first. Portfolios that are also imported from statements must be
excluded (``COINSTATS_EXCLUDE_PORTFOLIOS``), or their coins count twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from backend.db.models.asset import Asset, AssetType
from backend.db.models.trade_ledger import TradeEvent
from backend.services.integrations.coinstats.client import CoinStatsClient, CoinStatsError
from backend.services.ledger.loader import CadRates, compute_ledger
from backend.services.ledger.writer import LedgerConflict, LedgerWriter
from sqlalchemy import select
from sqlalchemy.orm import Session

LEDGER_SOURCE = "coinstats"
CREDITS_LIST = 5
CREDITS_COINS_PAGE = 8


@dataclass
class CoinStatsSyncReport:
    portfolios: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    holdings_seen: int = 0
    events_added: int = 0
    accounts_created: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    credits_used: int = 0


def parse_exclusions(value: str | None) -> set[str]:
    return {name.strip().lower() for name in (value or "").split(",") if name.strip()}


def sync_coinstats(
    db: Session, client: CoinStatsClient, *, on: date, exclude: set[str] | None = None
) -> CoinStatsSyncReport:
    """Write the holdings the ledger lacks as opening positions; report the rest. The caller commits."""
    exclude = exclude or set()
    report = CoinStatsSyncReport()
    writer = LedgerWriter(db, LEDGER_SOURCE)
    rates = CadRates(db)
    held: dict[tuple[str, str], Decimal] | None = None

    leaves = [leaf for portfolio in client.portfolios() for leaf in portfolio.leaves()]
    # The ledger currently identifies these accounts by label. Refuse an
    # ambiguous mapping before writing anything, even if labels are truncated.
    labels: set[str] = set()
    seen_ids: set[str] = set()
    for leaf in leaves:
        if leaf.name.lower() in exclude:
            continue
        label = f"CoinStats {leaf.name}"[:100].casefold()
        if not leaf.portfolio_id or leaf.portfolio_id in seen_ids or label in labels:
            raise CoinStatsError("Missing or duplicate CoinStats portfolio ID or name. Check the portfolio list.")
        labels.add(label)
        seen_ids.add(leaf.portfolio_id)
    for leaf in leaves:
        if leaf.name.lower() in exclude:
            report.excluded.append(leaf.name)
            continue
        report.portfolios.append(leaf.name)
        holdings = client.holdings(leaf.portfolio_id)
        account = writer.account(
            label=f"CoinStats {leaf.name}",
            broker="coinstats",
            account_type="non_registered",
            suffix=leaf.portfolio_id[-4:],
        )
        for h in holdings:
            if h.is_fiat or h.is_fake or h.count <= 0:
                continue
            report.holdings_seen += 1
            existing = db.execute(select(Asset).where(Asset.symbol == h.symbol)).scalar_one_or_none()
            if existing is not None and existing.asset_type != AssetType.CRYPTO:
                report.warnings.append(f"{h.symbol} already identifies a non-crypto asset. The coin was skipped.")
                continue
            currency = (existing.currency or "USD").upper() if existing is not None else "USD"
            price = h.average_buy_usd
            note = "Opening position from CoinStats, at its all-time average buy price"
            if price is not None and currency != "USD":
                found = rates.latest_on("USD", on) if currency == "CAD" else None
                if found is None:
                    report.warnings.append(
                        f"{h.symbol} in {account.label}: recorded in {currency}, and there is no rate to convert "
                        "CoinStats' USD average, so it isn't in the ledger."
                    )
                    continue
                price = price * found[0]
                note += f" (USD, converted at USDCAD {found[0]} of {found[1].isoformat()})"
                report.warnings.append(
                    f"{h.symbol} in {account.label}: CoinStats' USD average was converted to CAD at the "
                    f"{found[1].isoformat()} Bank of Canada rate. Import the real trades for an exact ACB."
                )
            try:
                security = writer.security(h.symbol, currency=currency, asset_type=AssetType.CRYPTO, name=h.name)
            except LedgerConflict as exc:
                report.warnings.append(f"{h.symbol} in {account.label}: {exc}")
                continue
            has_events = db.execute(
                select(TradeEvent.id).where(TradeEvent.account_id == account.id, TradeEvent.asset_id == security.id)
            ).first()
            if has_events is None:
                writer.add(
                    source_ref=f"opening:{leaf.portfolio_id}:{h.identifier}",
                    account=account,
                    type="TRANSFER_IN",
                    on=on,
                    asset=security,
                    quantity=h.count,
                    price=price,
                    currency=currency,
                    notes=note + ".",
                )
                if price is None:
                    report.warnings.append(
                        f"{h.symbol} in {account.label}: CoinStats has no average buy price, so its cost is unknown."
                    )
                continue
            if held is None:
                held = {(p.account.key, p.asset): p.quantity for p in compute_ledger(db).positions}
            quantity = held.get((account.label, security.symbol), Decimal(0))
            if quantity != h.count:
                report.warnings.append(
                    f"{h.symbol} in {account.label}: the ledger holds {quantity.normalize():f}, CoinStats "
                    f"{h.count.normalize():f}. Add the missing trades with the trade CSV."
                )

    report.events_added = writer.stats.added
    report.accounts_created = list(writer.stats.accounts_created)
    report.credits_used = CREDITS_LIST + CREDITS_COINS_PAGE * sum(
        1 for path in client.calls if path == "/v1/portfolio/coins"
    )
    return report
