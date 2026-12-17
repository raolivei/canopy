"""Trade ledger API: import the canonical trade CSV and list what the ledger holds.

* ``POST /v1/ledger/import/preview`` - check a file row by row; writes nothing to the ledger.
* ``POST /v1/ledger/import/commit`` - write the file's new rows in one batch. A file with
  any row error is refused with 422 and the same report.
* ``GET /v1/ledger/accounts`` - investment accounts with their event counts.
* ``GET /v1/ledger/events`` - ledger events, newest first.
* ``POST /v1/ledger/events`` - add one event by hand (same rules as a CSV row).
* ``PATCH /v1/ledger/events/{id}`` - fix price, fees, rate, transfer id, settlement date or notes.
* ``DELETE /v1/ledger/events/{id}`` - remove a manual or CSV event. Broker events come
  back on the next import, so they are corrected instead.
* ``PATCH /v1/ledger/accounts/{id}`` - rename an account or correct its broker or type.

Positions and both cost views are served by the portfolio endpoints once
they read the ledger (#155). The CSV format is in ``docs/TRADE_LEDGER.md``.
"""

from __future__ import annotations

import csv
import io

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.db.models.asset import Asset
from backend.db.models.trade_ledger import ACCOUNT_TYPES, InvestmentAccount, TradeEvent
from backend.db.session import DbSession
from backend.models.ledger import (
    InvestmentAccountOut,
    InvestmentAccountPatch,
    LedgerImportReport,
    LedgerImportRow,
    ManualEventIn,
    ManualEventResult,
    TradeEventOut,
    TradeEventPatch,
)
from backend.services.ledger.csv_import import (
    COLUMNS,
    MANUAL_SOURCE,
    SOURCE,
    ImportReport,
    RowResult,
    TradeCsvImporter,
    _decimal,
)

router = APIRouter(prefix="/v1/ledger", tags=["ledger"])

MAX_BYTES = 5 * 1024 * 1024


async def _read_upload(upload: UploadFile) -> str:
    content = await upload.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=400, detail=f"{upload.filename} is larger than {MAX_BYTES} bytes")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("latin-1")


def _report_out(report: ImportReport) -> LedgerImportReport:
    return LedgerImportReport(
        filename=report.filename,
        committed=report.committed,
        batch_id=report.batch_id,
        rows_total=len(report.rows),
        rows_new=report.count("new"),
        rows_duplicate=report.count("duplicate"),
        rows_error=report.count("error"),
        file_errors=report.file_errors,
        file_warnings=report.file_warnings,
        accounts_to_create=report.accounts_to_create,
        assets_to_create=report.assets_to_create,
        rows=[
            LedgerImportRow(
                line=r.line,
                status=r.status,
                date=r.date,
                type=r.type,
                account=r.account,
                ticker=r.ticker,
                errors=r.errors,
                warnings=r.warnings,
            )
            for r in report.rows
        ],
    )


@router.post("/import/preview", response_model=LedgerImportReport)
async def preview_import(db: DbSession, file: UploadFile = File(...)) -> LedgerImportReport:
    text = await _read_upload(file)
    report = TradeCsvImporter(db).preview(text, filename=file.filename)
    db.rollback()  # nothing but the shared rate cache (committed on its own) is kept
    return _report_out(report)


@router.post("/import/commit", response_model=LedgerImportReport)
async def commit_import(db: DbSession, file: UploadFile = File(...)) -> LedgerImportReport:
    text = await _read_upload(file)
    report = TradeCsvImporter(db).commit(text, filename=file.filename)
    out = _report_out(report)
    if not report.committed:
        db.rollback()
        raise HTTPException(status_code=422, detail=out.model_dump(mode="json"))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Some of these rows were imported at the same time by another request. Preview the file again.",
        ) from exc
    return out


@router.get("/accounts", response_model=list[InvestmentAccountOut])
def list_accounts(db: DbSession) -> list[InvestmentAccountOut]:
    counts = dict(
        db.execute(
            select(TradeEvent.account_id, func.count(TradeEvent.id))
            .where(TradeEvent.account_id.is_not(None))
            .group_by(TradeEvent.account_id)
        ).all()
    )
    accounts = db.execute(select(InvestmentAccount).order_by(InvestmentAccount.label)).scalars()
    return [_account_out(a, counts.get(a.id, 0)) for a in accounts]


def _account_out(a: InvestmentAccount, events: int) -> InvestmentAccountOut:
    return InvestmentAccountOut(
        id=a.id,
        label=a.label,
        broker=a.broker,
        account_type=a.account_type,
        registered=a.is_registered,
        events=events,
    )


@router.patch("/accounts/{account_id}", response_model=InvestmentAccountOut)
def update_account(account_id: int, patch: InvestmentAccountPatch, db: DbSession) -> InvestmentAccountOut:
    account = db.get(InvestmentAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    values = patch.model_dump(exclude_unset=True)
    if "account_type" in values:
        account_type = (values["account_type"] or "").strip().lower()
        if account_type not in ACCOUNT_TYPES:
            raise HTTPException(status_code=422, detail=f"account_type must be one of: {', '.join(ACCOUNT_TYPES)}.")
        account.account_type = account_type
    for key, limit in (("label", 100), ("broker", 50)):
        if key in values:
            text = (values[key] or "").strip()
            if not text or len(text) > limit:
                raise HTTPException(status_code=422, detail=f"{key} must be 1 to {limit} characters.")
            setattr(account, key, text)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Another account already has this label.") from exc
    events = db.execute(select(func.count(TradeEvent.id)).where(TradeEvent.account_id == account.id)).scalar_one()
    return _account_out(account, events)


@router.get("/events", response_model=list[TradeEventOut])
def list_events(
    db: DbSession,
    account: str | None = Query(None, description="Account label"),
    ticker: str | None = Query(None),
    limit: int = Query(500, ge=1, le=5000),
) -> list[TradeEventOut]:
    stmt = (
        select(TradeEvent, InvestmentAccount.label, Asset.symbol)
        .outerjoin(InvestmentAccount, InvestmentAccount.id == TradeEvent.account_id)
        .outerjoin(Asset, Asset.id == TradeEvent.asset_id)
        .order_by(TradeEvent.date.desc(), TradeEvent.id.desc())
        .limit(limit)
    )
    if account is not None:
        stmt = stmt.where(InvestmentAccount.label == account)
    if ticker is not None:
        stmt = stmt.where(Asset.symbol == ticker.strip().upper())
    return [_event_out(e, label, symbol) for e, label, symbol in db.execute(stmt).all()]


def _event_out(e: TradeEvent, label: str | None, symbol: str | None) -> TradeEventOut:
    return TradeEventOut(
        id=e.id,
        date=e.date,
        settlement_date=e.settlement_date,
        type=e.type,
        account=label,
        ticker=symbol,
        quantity=e.quantity,
        price=e.price,
        amount=e.amount,
        currency=e.currency,
        fees=e.fees,
        fx_rate_to_cad=e.fx_rate_to_cad,
        transfer_id=e.transfer_id,
        source=e.source,
        import_batch_id=e.import_batch_id,
        notes=e.notes,
    )


def _load_event(db, event_id: int) -> TradeEventOut:
    row = db.execute(
        select(TradeEvent, InvestmentAccount.label, Asset.symbol)
        .outerjoin(InvestmentAccount, InvestmentAccount.id == TradeEvent.account_id)
        .outerjoin(Asset, Asset.id == TradeEvent.asset_id)
        .where(TradeEvent.id == event_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Event not found")
    return _event_out(*row)


def _csv_value(value) -> str:
    if value is None:
        return ""
    return f"{value:f}" if hasattr(value, "is_finite") else str(value)


@router.post("/events", response_model=ManualEventResult, status_code=status.HTTP_201_CREATED)
def add_event(event: ManualEventIn, db: DbSession) -> ManualEventResult:
    """Add one event, checked exactly like a CSV row. Errors come back as 422 with the messages."""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    values = event.model_dump()
    writer.writerow({c: _csv_value(values.get(c)) for c in COLUMNS})
    report = TradeCsvImporter(db, source=MANUAL_SOURCE).commit(out.getvalue())
    if not report.committed:
        db.rollback()
        problems = report.file_errors + [e for r in report.rows for e in r.errors]
        raise HTTPException(status_code=422, detail=problems)
    db.commit()
    stored = db.execute(
        select(TradeEvent.id).where(
            TradeEvent.source == MANUAL_SOURCE, TradeEvent.source_ref == report.rows[0].source_ref
        )
    ).scalar_one()
    return ManualEventResult(event=_load_event(db, stored), warnings=report.rows[0].warnings)


@router.patch("/events/{event_id}", response_model=TradeEventOut)
def update_event(event_id: int, patch: TradeEventPatch, db: DbSession) -> TradeEventOut:
    event = db.get(TradeEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")
    values = patch.model_dump(exclude_unset=True)
    check = RowResult(line=0)
    numbers = {"price": "price", "fees": "fees", "fx_rate_to_cad": "fx_rate"}
    for field, column in numbers.items():
        if field not in values:
            continue
        raw = values[field]
        if raw is None:
            if field == "fees":
                values[field] = 0
            continue
        parsed = _decimal({column: f"{raw:f}"}, column, check)
        if parsed is not None and parsed < 0 or (column == "fx_rate" and parsed is not None and parsed <= 0):
            check.error(f"{column} must be above zero." if column == "fx_rate" else f"{column} can't be negative.")
        values[field] = parsed
    if values.get("fx_rate_to_cad") is not None and event.currency == "CAD" and values["fx_rate_to_cad"] != 1:
        check.error("A CAD event can't have an fx_rate other than 1.")
    if values.get("settlement_date") is not None and values["settlement_date"] < event.date:
        check.error("settlement_date is before date.")
    if values.get("transfer_id") is not None:
        values["transfer_id"] = values["transfer_id"].strip() or None
        if values["transfer_id"] and len(values["transfer_id"]) > 64:
            check.error("transfer_id is longer than 64 characters.")
    if check.errors:
        raise HTTPException(status_code=422, detail=check.errors)
    for field, value in values.items():
        setattr(event, field, value)
    db.commit()
    return _load_event(db, event_id)


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event(event_id: int, db: DbSession) -> Response:
    event = db.get(TradeEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")
    if event.source not in (SOURCE, MANUAL_SOURCE):
        raise HTTPException(
            status_code=409,
            detail=f"This event came from {event.source} and would come back on the next import. Correct it instead.",
        )
    db.delete(event)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
