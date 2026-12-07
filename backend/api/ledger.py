"""Trade ledger API: import the canonical trade CSV and list what the ledger holds.

* ``POST /v1/ledger/import/preview`` - check a file row by row; writes nothing to the ledger.
* ``POST /v1/ledger/import/commit`` - write the file's new rows in one batch. A file with
  any row error is refused with 422 and the same report.
* ``GET /v1/ledger/accounts`` - investment accounts with their event counts.
* ``GET /v1/ledger/events`` - ledger events, newest first.

Positions and both cost views are served by the portfolio endpoints once
they read the ledger (#155). The CSV format is in ``docs/TRADE_LEDGER.md``.
"""

from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.db.models.asset import Asset
from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent
from backend.db.session import DbSession
from backend.models.ledger import (
    InvestmentAccountOut,
    LedgerImportReport,
    LedgerImportRow,
    TradeEventOut,
)
from backend.services.ledger.csv_import import ImportReport, TradeCsvImporter

router = APIRouter(prefix="/v1/ledger", tags=["ledger"])

MAX_BYTES = 5 * 1024 * 1024


async def _read_upload(upload: UploadFile) -> str:
    content = await upload.read()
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
    return [
        InvestmentAccountOut(
            id=a.id,
            label=a.label,
            broker=a.broker,
            account_type=a.account_type,
            registered=a.is_registered,
            events=counts.get(a.id, 0),
        )
        for a in accounts
    ]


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
    return [
        TradeEventOut(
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
        for e, label, symbol in db.execute(stmt).all()
    ]
