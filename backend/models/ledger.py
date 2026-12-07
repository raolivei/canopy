"""Pydantic schemas for the trade ledger API (``/v1/ledger``).

Quantities, prices and rates keep full precision in Python and go out as JSON
numbers, like FX rates elsewhere. Ledger amounts can be in any ISO currency.
"""

from __future__ import annotations

import datetime as dt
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
