"""Pydantic schemas for the trade ledger API (``/v1/ledger``).

Quantities, prices and rates keep full precision in Python and go out as JSON
numbers, like FX rates elsewhere. Ledger amounts can be in any ISO currency.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from backend.models.money import Rate


class LedgerImportRow(BaseModel):
    line: int
    status: Literal["new", "duplicate", "error"]
    date: dt.date | None
    type: str | None
    account: str | None
    ticker: str | None
    errors: list[str]
    warnings: list[str]


class LedgerImportReport(BaseModel):
    """What a file would add (preview) or added (commit), row by row."""

    filename: str | None
    committed: bool
    batch_id: str | None
    rows_total: int
    rows_new: int
    rows_duplicate: int
    rows_error: int
    file_errors: list[str]
    file_warnings: list[str]
    accounts_to_create: list[str]
    assets_to_create: list[str]
    rows: list[LedgerImportRow]


class InvestmentAccountOut(BaseModel):
    id: int
    label: str
    broker: str
    account_type: str
    registered: bool
    events: int


class TradeEventOut(BaseModel):
    id: int
    date: dt.date
    settlement_date: dt.date | None
    type: str
    account: str | None
    ticker: str | None
    quantity: Rate | None
    price: Rate | None
    amount: Rate | None
    currency: str
    fees: Rate
    fx_rate_to_cad: Rate | None
    transfer_id: str | None
    source: str
    import_batch_id: str | None
    notes: str | None


class ManualEventIn(BaseModel):
    """One ledger event entered by hand. Same fields and rules as a canonical CSV row."""

    date: dt.date
    account: str | None = None
    broker: str | None = None
    account_type: str | None = None
    type: str
    ticker: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    amount: Decimal | None = None
    currency: str
    fees: Decimal | None = None
    fx_rate: Decimal | None = None
    transfer_id: str | None = None
    settlement_date: dt.date | None = None
    asset_type: str | None = None
    notes: str | None = None


class ManualEventResult(BaseModel):
    event: TradeEventOut
    warnings: list[str]


class TradeEventPatch(BaseModel):
    """Fixes for a stored event: the values a flag usually asks for. Send ``null`` to clear one."""

    price: Decimal | None = None
    fees: Decimal | None = None
    fx_rate_to_cad: Decimal | None = None
    transfer_id: str | None = None
    settlement_date: dt.date | None = None
    notes: str | None = None


class InvestmentAccountPatch(BaseModel):
    label: str | None = None
    broker: str | None = None
    account_type: str | None = None


# ---------------------------------------------------------------------------
# Positions and gains from the ledger (/v1/portfolio)
# ---------------------------------------------------------------------------


class LedgerFlagOut(BaseModel):
    code: str
    message: str
    account: str | None
    ticker: str | None
    event_ids: list[int | str]


class FxRateUsed(BaseModel):
    currency: str
    rate: Rate
    as_of: dt.date


class PositionOut(BaseModel):
    """A holding valued on ``as_of``. Account fields are null in the tax view."""

    ticker: str
    name: str | None
    asset_type: str | None
    currency: str
    account: str | None
    broker: str | None
    account_type: str | None
    registered: bool | None
    quantity: Rate
    average_cost: Rate | None
    cost: Rate | None
    average_cost_cad: Rate | None
    cost_cad: Rate | None
    price: Rate | None
    price_as_of: dt.date | None
    market_value: Rate | None
    market_value_cad: Rate | None
    unrealized_gain: Rate | None
    unrealized_gain_cad: Rate | None
    unrealized_pct: Rate | None
    weight: Rate | None
    first_acquired: dt.date | None
    flags: list[str]


class PositionTotals(BaseModel):
    market_value_cad: Rate
    cost_cad: Rate
    unrealized_gain_cad: Rate | None
    unrealized_pct: Rate | None
    complete: bool  # false when any row's market value or cost is unknown; the sums then cover known rows only


class PositionsResponse(BaseModel):
    view: Literal["account", "tax"]
    as_of: dt.date
    source: str
    totals: PositionTotals
    positions: list[PositionOut]
    fx_rates: list[FxRateUsed]
    flags: list[LedgerFlagOut]


class RealizedOut(BaseModel):
    date: dt.date
    tax_year: int | None
    account: str | None
    ticker: str
    quantity: Rate
    currency: str
    proceeds: Rate | None
    cost: Rate | None
    gain: Rate | None
    proceeds_cad: Rate | None
    cost_cad: Rate | None
    gain_cad: Rate | None
    kind: str  # sale, or deemed (taxable to registered, tax view)
    loss_denied: bool


class RealizedResponse(BaseModel):
    view: Literal["account", "tax"]
    year: int | None
    gains_cad_by_year: dict[int, Rate | None]  # null for a year with any unknown gain
    realized: list[RealizedOut]


class IncomeOut(BaseModel):
    date: dt.date
    account: str
    ticker: str | None
    currency: str
    amount: Rate
    amount_cad: Rate | None


class IncomeResponse(BaseModel):
    year: int | None
    total_cad: Rate
    complete: bool
    dividends: list[IncomeOut]
