"""``GET /v1/networth/timeline``: net worth over time, by the rules in ``backend/services/networth.py``."""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.db.session import DbSession
from backend.models.money import Rate
from backend.services.networth import STALE_DAYS, month_ends, timeline

router = APIRouter(prefix="/v1/networth", tags=["networth"])


class TimelinePointOut(BaseModel):
    date: dt.date
    net_worth: Rate
    investments: Rate
    holdings: Rate
    cash: Rate
    debt: Rate
    complete: bool
    unpriced: list[str]
    unconverted: dict[str, Rate]
    stale_accounts: int


class TimelineOut(BaseModel):
    currency: str = "CAD"
    stale_after_days: int = STALE_DAYS
    points: list[TimelinePointOut]


@router.get("/timeline", response_model=TimelineOut)
def get_timeline(
    db: DbSession,
    start: dt.date | None = Query(None, description="First month end to include (default: earliest data)"),
    end: dt.date | None = Query(None, description="Last point (default: today)"),
) -> TimelineOut:
    today = dt.date.today()
    end = end or today
    if end > today:
        raise HTTPException(status_code=422, detail="end is in the future")
    if start is not None and start > end:
        raise HTTPException(status_code=422, detail="start is after end")
    points = timeline(db, dates=month_ends(start, end) if start else None, today=end)
    return TimelineOut(
        points=[
            TimelinePointOut(
                date=p.date,
                net_worth=p.net_worth,
                investments=p.investments,
                holdings=p.holdings,
                cash=p.cash,
                debt=p.debt,
                complete=p.complete,
                unpriced=p.unpriced,
                unconverted=p.unconverted,
                stale_accounts=p.stale_accounts,
            )
            for p in points
        ]
    )
