"""Write ledger events from broker imports and syncs (Wealthsimple, Questrade).

The canonical CSV has its own importer (:mod:`csv_import`) with a preview step.
Broker writers use this module instead: they find or create the investment
account and the security, then add one event per broker row, keyed by a
``source_ref`` that is stable across re-imports. An event that already exists
is left alone, so a re-import never duplicates or overwrites, and an account
type someone corrected is never reset.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from backend.db.models.asset import Asset, AssetType
from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent
from backend.services.ledger.csv_import import SCALES
from backend.services.portfolio_calculator import BALANCE_BASED_ASSET_TYPES
from sqlalchemy import func, select
from sqlalchemy.orm import Session


class LedgerConflict(ValueError):
    """A broker row that can't be written without guessing (reported, never raised to the caller's user)."""


def _scaled(value: Decimal | None, column: str) -> Decimal | None:
    if value is None:
        return None
    return value.quantize(Decimal(1).scaleb(-SCALES[column]))


@dataclass
class LedgerWriteStats:
    added: int = 0
    existing: int = 0
    accounts_created: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class LedgerWriter:
    """Find-or-create accounts and securities, and add events once, for one broker source."""

    def __init__(self, db: Session, source: str) -> None:
        self.db = db
        self.source = source
        self.stats = LedgerWriteStats()
        self._accounts: dict[tuple[int | None, str], InvestmentAccount] = {}
        self._refs: set[str] = set()

    # -- accounts -----------------------------------------------------------------

    def account(
        self, *, label: str, broker: str, account_type: str, asset_id: int | None = None, suffix: str | None = None
    ) -> InvestmentAccount:
        """The investment account linked to ``asset_id`` (or named ``label``), created when missing.

        An account with the same label at the same broker is reused and linked.
        ``suffix`` is appended to the label when another account already uses it.
        """
        key = (asset_id, label)
        if key in self._accounts:
            return self._accounts[key]
        account = None
        if asset_id is not None:
            account = self.db.execute(
                select(InvestmentAccount).where(InvestmentAccount.asset_id == asset_id)
            ).scalar_one_or_none()
        if account is None:
            by_label = self.db.execute(
                select(InvestmentAccount).where(InvestmentAccount.label == label)
            ).scalar_one_or_none()
            # The same label at the same broker is the same account (e.g. created from a CSV first).
            same = by_label is not None and by_label.broker == broker
            if same and (asset_id is None or by_label.asset_id in (None, asset_id)):
                account = by_label
                if asset_id is not None and account.asset_id is None:
                    account.asset_id = asset_id
            elif by_label is not None:
                label = f"{label} {suffix}" if suffix else f"{label} {asset_id}"
        if account is None:
            account = InvestmentAccount(
                label=label[:100], broker=broker[:50], account_type=account_type, asset_id=asset_id
            )
            self.db.add(account)
            self.db.flush()
            self.stats.accounts_created.append(account.label)
        self._accounts[key] = account
        return account

    # -- securities ----------------------------------------------------------------

    def security(self, symbol: str, *, currency: str, asset_type: AssetType, name: str | None = None) -> Asset:
        """The security ``symbol``. A new one is created in ``currency``.

        An existing security this source created with another currency (the old
        Wealthsimple importer defaulted every ticker to USD) is corrected while it
        has no ledger events in its old currency. Anything else raises
        :class:`LedgerConflict`.
        """
        symbol = symbol.strip().upper()
        asset = self.db.execute(select(Asset).where(Asset.symbol == symbol)).scalar_one_or_none()
        if asset is None:
            asset = Asset(
                symbol=symbol,
                name=(name or symbol)[:255],
                asset_type=asset_type,
                currency=currency,
                country=None,
                sync_source=self.source,
            )
            self.db.add(asset)
            self.db.flush()
            return asset
        if asset.is_liability or asset.asset_type in BALANCE_BASED_ASSET_TYPES:
            raise LedgerConflict(f"{symbol} is the symbol of an account in Canopy, not a security.")
        held_in = (asset.currency or "CAD").upper()
        if held_in != currency:
            in_old_currency = self.db.execute(
                select(func.count(TradeEvent.id)).where(
                    TradeEvent.asset_id == asset.id,
                    TradeEvent.currency == held_in,
                    TradeEvent.type.in_(("BUY", "SELL", "TRANSFER_IN", "TRANSFER_OUT")),
                )
            ).scalar_one()
            if asset.sync_source == self.source and not in_old_currency:
                asset.currency = currency
            else:
                raise LedgerConflict(f"{symbol} trades in {held_in}, but this {self.source} row is in {currency}.")
        return asset

    # -- events ----------------------------------------------------------------------

    def exists(self, source_ref: str) -> bool:
        if source_ref in self._refs:
            return True
        found = self.db.execute(
            select(TradeEvent.id).where(TradeEvent.source == self.source, TradeEvent.source_ref == source_ref)
        ).first()
        return found is not None

    def add(
        self,
        *,
        source_ref: str,
        account: InvestmentAccount | None,
        type: str,
        on: date,
        currency: str,
        asset: Asset | None = None,
        quantity: Decimal | None = None,
        price: Decimal | None = None,
        amount: Decimal | None = None,
        fees: Decimal = Decimal(0),
        fx_rate: Decimal | None = None,
        transfer_id: str | None = None,
        settlement_date: date | None = None,
        notes: str | None = None,
        batch_id: str | None = None,
    ) -> bool:
        """Add the event unless one with ``source_ref`` exists. Returns whether it was added."""
        if self.exists(source_ref):
            self.stats.existing += 1
            return False
        self.db.add(
            TradeEvent(
                account_id=account.id if account is not None else None,
                asset_id=asset.id if asset is not None else None,
                date=on,
                settlement_date=settlement_date if settlement_date and settlement_date > on else None,
                type=type,
                quantity=_scaled(quantity, "quantity"),
                price=_scaled(price, "price"),
                amount=_scaled(amount, "amount"),
                currency=currency,
                fees=_scaled(fees, "fees"),
                fx_rate_to_cad=_scaled(fx_rate, "fx_rate"),
                transfer_id=transfer_id,
                source=self.source,
                source_ref=source_ref,
                import_batch_id=batch_id,
                notes=notes,
            )
        )
        self._refs.add(source_ref)
        self.stats.added += 1
        return True
