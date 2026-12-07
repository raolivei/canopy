"""Investment positions, realized gains and dividend income from the trade ledger (#155).

* ``GET /v1/portfolio/positions?view=account|tax&as_of=`` - holdings valued on a date.
* ``GET /v1/portfolio/realized?view=account|tax&year=`` - sales and their gains.
* ``GET /v1/portfolio/income?year=`` - dividends.

These read ``trade_events`` only. The older ``/v1/portfolio/lots`` endpoints
are deprecated and stay until the investments page moves here.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query

from backend.db.session import DbSession
from backend.models.ledger import (
    FxRateUsed,
    IncomeOut,
    IncomeResponse,
    LedgerFlagOut,
    PositionOut,
    PositionsResponse,
    PositionTotals,
    RealizedOut,
    RealizedResponse,
)
from backend.services.ledger.engine import Flag
from backend.services.ledger.loader import compute_ledger
from backend.services.ledger.positions import SOURCE_LABEL, value

router = APIRouter(prefix="/v1/portfolio", tags=["portfolio"])

ZERO = Decimal(0)


def _view(view: str) -> str:
    if view not in ("account", "tax"):
        raise HTTPException(status_code=422, detail="view must be 'account' or 'tax'")
    return view


def _flag_out(f: Flag) -> LedgerFlagOut:
    return LedgerFlagOut(
        code=f.code.value, message=f.message, account=f.account, ticker=f.asset, event_ids=list(f.event_ids)
    )


@router.get("/positions", response_model=PositionsResponse)
def get_positions(
    db: DbSession,
    view: str = Query("account", description="account (per-account average cost) or tax (CAD ACB pool)"),
    as_of: date | None = Query(None, description="Valuation date; defaults to today"),
) -> PositionsResponse:
    valuation = value(db, view=_view(view), as_of=as_of)
    return PositionsResponse(
        view=valuation.view,
        as_of=valuation.as_of,
        source=SOURCE_LABEL,
        totals=PositionTotals(**valuation.totals),
        positions=[
            PositionOut(
                ticker=r.ticker,
                name=r.name,
                asset_type=r.asset_type,
                currency=r.currency,
                account=r.account,
                broker=r.broker,
                account_type=r.account_type,
                registered=r.registered,
                quantity=r.quantity,
                average_cost=r.average_cost,
                cost=r.cost,
                average_cost_cad=r.average_cost_cad,
                cost_cad=r.cost_cad,
                price=r.price,
                price_as_of=r.price_as_of,
                market_value=r.market_value,
                market_value_cad=r.market_value_cad,
                unrealized_gain=r.unrealized_gain,
                unrealized_gain_cad=r.unrealized_gain_cad,
                unrealized_pct=r.unrealized_pct,
                weight=r.weight,
                first_acquired=r.first_acquired,
                flags=r.flags,
            )
            for r in valuation.rows
        ],
        fx_rates=[FxRateUsed(currency=r.currency, rate=r.rate, as_of=r.as_of) for r in valuation.rates],
        flags=[_flag_out(f) for f in valuation.flags],
    )


@router.get("/realized", response_model=RealizedResponse)
def get_realized(
    db: DbSession,
    view: str = Query("account"),
    year: int | None = Query(None, description="Tax year (tax view) or calendar year of the sale (account view)"),
) -> RealizedResponse:
    view = _view(view)
    result = compute_ledger(db)
    if view == "account":
        rows = [
            RealizedOut(
                date=r.date,
                tax_year=None,
                account=r.account.key,
                ticker=r.asset,
                quantity=r.quantity,
                currency=r.currency,
                proceeds=r.proceeds,
                cost=r.cost,
                gain=r.gain,
                proceeds_cad=r.proceeds_cad,
                cost_cad=r.cost_cad,
                gain_cad=r.gain_cad,
                kind="sale",
                loss_denied=False,
            )
            for r in result.realized
            if year is None or r.date.year == year
        ]
    else:
        rows = [
            RealizedOut(
                date=r.date,
                tax_year=r.tax_year,
                account=None,
                ticker=r.asset,
                quantity=r.quantity,
                currency="CAD",
                proceeds=None,
                cost=None,
                gain=None,
                proceeds_cad=r.proceeds_cad,
                cost_cad=r.acb_cad,
                gain_cad=r.gain_cad,
                kind=r.kind,
                loss_denied=r.loss_denied,
            )
            for r in result.tax_realized
            if year is None or r.tax_year == year
        ]
    rows.sort(key=lambda r: (r.date, r.ticker))
    by_year = result.tax_gains_by_year()
    return RealizedResponse(
        view=view,
        year=year,
        gains_cad_by_year={y: g for y, g in sorted(by_year.items()) if year is None or y == year},
        realized=rows,
    )


@router.get("/income", response_model=IncomeResponse)
def get_income(db: DbSession, year: int | None = Query(None)) -> IncomeResponse:
    result = compute_ledger(db)
    dividends = [d for d in result.dividends if year is None or d.date.year == year]
    dividends.sort(key=lambda d: (d.date, d.account.key))
    return IncomeResponse(
        year=year,
        total_cad=sum((d.amount_cad for d in dividends if d.amount_cad is not None), ZERO),
        complete=all(d.amount_cad is not None for d in dividends),
        dividends=[
            IncomeOut(
                date=d.date,
                account=d.account.key,
                ticker=d.asset,
                currency=d.currency,
                amount=d.amount,
                amount_cad=d.amount_cad,
            )
            for d in dividends
        ],
    )
