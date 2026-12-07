"""Trade ledger: investment accounts and the events that happen in them (#155).

The ledger is the source of truth for investment positions. Quantities,
average cost, realized gains and the CRA adjusted cost base are derived from
these rows (``backend/services/ledger``), never copied from a broker
snapshot, so cost survives a move between brokers.

Like the Exchange ledger, events accept any ISO 4217 currency. The CAD value
of a trade comes from the rate on the row (taken from the import file) or,
when there is none, from the Bank of Canada rate for the trade date, looked
up when the ledger is read. See ``docs/TRADE_LEDGER.md``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base

ACCOUNT_TYPES = ("tfsa", "rrsp", "fhsa", "resp", "rrif", "lira", "non_registered")
"""Registered plans, plus ``non_registered`` (taxable). Only taxable accounts enter the CRA ACB pool."""

EVENT_TYPES = ("BUY", "SELL", "DIV", "FEE", "TRANSFER_IN", "TRANSFER_OUT", "SPLIT", "DEPOSIT", "WITHDRAW")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class InvestmentAccount(Base):
    """An account that holds investments, identified by a stable label such as ``TFSA-1``.

    The broker is an attribute, so the same securities keep their cost
    when they move to an account at another broker.
    """

    __tablename__ = "investment_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(100))
    broker: Mapped[str] = mapped_column(String(50))
    account_type: Mapped[str] = mapped_column(String(20))
    # The balance-based ``Asset`` row for the same account (its statement
    # total), so positions plus cash can be reconciled against it later.
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id", ondelete="SET NULL"), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("label", name="uq_investment_accounts_label"),
        CheckConstraint(_in_list("account_type", ACCOUNT_TYPES), name="ck_investment_accounts_account_type"),
    )

    @property
    def is_registered(self) -> bool:
        return self.account_type != "non_registered"

    def __repr__(self) -> str:
        return f"<InvestmentAccount({self.label} {self.account_type} at {self.broker})>"


class TradeEvent(Base):
    """One ledger event: a trade, a dividend, a fee, a transfer leg, a split or a cash movement.

    Field use by type (validated on import, see ``docs/TRADE_LEDGER.md``):

    * ``BUY`` / ``SELL``: ``quantity`` and ``price`` in ``currency``; ``fees``
      add to cost on a buy and reduce proceeds on a sell.
    * ``TRANSFER_OUT`` / ``TRANSFER_IN``: ``quantity``; legs pair on
      ``transfer_id`` and security. ``price`` on an unmatched ``TRANSFER_IN``
      is the cost per unit, and on a move between a registered and a taxable
      account it is the fair market value per unit.
    * ``SPLIT``: ``quantity`` is the ratio (2 for a 2-for-1, 0.1 for a
      1-for-10). A split applies to the security in every account, so it
      has no account.
    * ``DIV`` / ``FEE`` / ``DEPOSIT`` / ``WITHDRAW``: ``amount`` in ``currency``.
    """

    __tablename__ = "trade_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("investment_accounts.id"), nullable=True, index=True)
    date: Mapped[dt.date] = mapped_column(Date, index=True)
    # Assigns a sale to its tax year when it settles in the next year.
    settlement_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    type: Mapped[str] = mapped_column(String(16))
    asset_id: Mapped[int | None] = mapped_column(ForeignKey("assets.id"), nullable=True, index=True)

    quantity: Mapped[Decimal | None] = mapped_column(Numeric(28, 12), nullable=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(28, 12), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    currency: Mapped[str] = mapped_column(String(3))
    fees: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=Decimal("0"), server_default="0")
    # 1 unit of ``currency`` in CAD, when the import file gave one. Otherwise
    # the Bank of Canada rate is looked up when the ledger is read.
    fx_rate_to_cad: Mapped[Decimal | None] = mapped_column(Numeric(18, 8), nullable=True)

    transfer_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(20), default="manual", server_default="manual")
    # Dedup key within ``source``: the broker's reference, or a hash of the row.
    source_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    import_batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint(_in_list("type", EVENT_TYPES), name="ck_trade_events_type"),
        CheckConstraint("account_id IS NOT NULL OR type = 'SPLIT'", name="ck_trade_events_account"),
        Index(
            "uq_trade_events_source_ref",
            "source",
            "source_ref",
            unique=True,
            postgresql_where=text("source_ref IS NOT NULL"),
            sqlite_where=text("source_ref IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:
        return f"<TradeEvent({self.date} {self.type} {self.quantity} @ {self.price} {self.currency})>"
