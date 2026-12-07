"""Accounts API — cash + credit card + line of credit.

Reads directly from the tables populated by the Wealthsimple (and future
RBC) CSV importers so the Accounts page is always in sync with what was
imported.

Investments live on the Portfolio / Holdings pages and are intentionally
not returned here. This endpoint is for "money you spend from" (bank
accounts) and "money you owe" (credit cards, LOC, loans).

Currency views
--------------

Canopy supports the Questrade-style four-way view toggle (CAD, USD,
Combined CAD, Combined USD). The response always returns:

* ``accounts[]`` — every account with its *native* balance + currency.
* ``totals_by_currency`` — per-currency cash / debt / net roll-ups.
* ``totals_combined`` — cross-currency roll-ups expressed in both CAD
  and USD, so the UI can swap views without a second round trip.
* ``fx`` — the USD/CAD rate used for the combined math, with an
  ``is_stale`` flag for the frontend banner.

The top-level ``summary`` field is kept for back-compat with older
clients and mirrors the CAD-native section.

Dates and freshness
-------------------

``balance_as_of`` is the date the shown balance was true: the dated
balance snapshot it came from, or the moment a manual entry or a live
API sync (Wise) wrote it. ``updated_at`` is when Canopy last changed the
balance, which for imports is the import time, so it is never used as the
as-of date. A balance older than ``STALE_AFTER_DAYS`` is ``stale``; one
without a known date is ``unknown``. See ``docs/CALCULATION_CONTRACT.md``.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, desc, func, select

from backend.api.transactions import _db_to_response
from backend.db.models.account_balance_history import AccountBalanceHistory
from backend.db.models.asset import Asset, AssetType
from backend.db.models.liability import Liability, LiabilityBalanceHistory
from backend.db.models.transaction import Transaction as TransactionModel
from backend.db.session import DbSession
from backend.models.transaction import Transaction
from backend.services import fx as fx_service
from backend.services.fx import DISPLAY_FALLBACK_USDCAD
from backend.services.monarch.parser import AccountClass, classify_monarch_account_label

router = APIRouter(prefix="/v1/accounts", tags=["accounts"])


AccountKind = Literal["checking", "savings", "cash", "credit", "loan", "line_of_credit"]
Freshness = Literal["current", "stale", "unknown"]

# Statements are monthly, so a balance up to about six weeks old is normal.
STALE_AFTER_DAYS = 45

RECENT_TRANSACTIONS_LIMIT = 20


_CASH_ASSET_TYPES = {
    AssetType.CASH,
    AssetType.BANK_ACCOUNT,
    AssetType.BANK_CHECKING,
    AssetType.BANK_SAVINGS,
}


_LIABILITY_KIND_MAP: dict[str, AccountKind] = {
    "credit_card": "credit",
    "line_of_credit": "line_of_credit",
    "mortgage": "loan",
    "car_loan": "loan",
    "personal_loan": "loan",
    "student_loan": "loan",
    "other": "loan",
}


_ASSET_KIND_MAP: dict[AssetType, AccountKind] = {
    AssetType.BANK_CHECKING: "checking",
    AssetType.BANK_SAVINGS: "savings",
    AssetType.BANK_ACCOUNT: "checking",
    AssetType.CASH: "cash",
}


_CASH_KINDS: tuple[AccountKind, ...] = ("checking", "savings", "cash")
_DEBT_KINDS: tuple[AccountKind, ...] = ("credit", "loan", "line_of_credit")


class AccountResponse(BaseModel):
    """A single bank / credit / loan account shown on the Accounts page."""

    id: str  # "asset:42" or "liability:7" so the frontend has a stable key
    name: str
    kind: AccountKind
    balance: float  # Positive for assets, positive for liabilities (amount owed)
    currency: str
    institution: str | None = None
    external_account_id: str | None = None
    last4: str | None = None
    source: str | None = None  # e.g. "wealthsimple"
    updated_at: datetime | None = None  # when Canopy last changed the balance
    balance_as_of: date | None = None  # the date the balance was true; None when unknown
    freshness: Freshness = "unknown"

    # Credit cards, lines of credit and loans only.
    liability_type: str | None = None  # e.g. "credit_card", "car_loan"
    credit_limit: float | None = None
    available_credit: float | None = None
    utilization: float | None = None  # amount owed / limit: 0.25 = 25 %, above 1 when over the limit
    apr: float | None = None  # 0.1999 = 19.99 %
    minimum_payment: float | None = None
    fixed_payment: float | None = None  # loans with a set monthly payment
    next_payment_due: date | None = None
    last_statement_balance: float | None = None
    last_statement_date: date | None = None
    original_principal: float | None = None


class CurrencyTotals(BaseModel):
    """Cash / debt / net triple for a single currency bucket."""

    cash: float
    debt: float
    net: float


class CombinedTotals(BaseModel):
    """Cross-currency roll-up expressed in a single target currency."""

    cash: float
    debt: float
    net: float
    currency: str


class FxInfo(BaseModel):
    """USD/CAD rate metadata used for combined conversion."""

    usd_cad_rate: float | None
    as_of_date: str | None  # ISO date string
    source: str | None
    is_stale: bool


class AccountsSummary(BaseModel):
    """Roll-up totals for the Accounts page header (legacy CAD-native shape)."""

    total_cash: float
    total_debt: float
    net_cash: float  # cash - debt
    currency: str = "CAD"


class AccountsResponse(BaseModel):
    summary: AccountsSummary
    accounts: list[AccountResponse]
    totals_by_currency: dict[str, CurrencyTotals]
    totals_combined: dict[str, CombinedTotals]
    fx: FxInfo


class BalancePoint(BaseModel):
    """One dated balance, in the account's own currency."""

    as_of: date
    balance: float


class AccountDetailResponse(BaseModel):
    """One account with its balance history and latest transactions."""

    account: AccountResponse
    history: list[BalancePoint]  # oldest first
    recent_transactions: list[Transaction]  # newest first, matched on the exact account name


def _today() -> date:
    return datetime.now(UTC).date()


def freshness_for(as_of: date | None, today: date) -> Freshness:
    """``stale`` when the balance is older than ``STALE_AFTER_DAYS``; ``unknown`` without a date."""
    if as_of is None:
        return "unknown"
    return "stale" if (today - as_of).days > STALE_AFTER_DAYS else "current"


def _as_date(value: date | datetime | None) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value


def _float(value: Decimal | None) -> float | None:
    return float(value) if value is not None else None


def _is_manual(asset: Asset) -> bool:
    return (asset.sync_source or "MANUAL").upper() == "MANUAL"


def _is_listed_cash_asset(asset: Asset) -> bool:
    """The list's rule: cash asset types, plus legacy Monarch rows the classifier now calls cash.

    Monarch mis-imports used to persist ``asset_type=other`` for labels that
    are now classified as cash (e.g. ``Individual (...`` with Unicode
    ellipsis, or pre-parser-regression rows). Including them lets the
    Accounts page heal without a destructive re-import.
    """
    if asset.is_liability is not False:
        return False
    if asset.asset_type in _CASH_ASSET_TYPES:
        return True
    return (
        asset.asset_type == AssetType.OTHER
        and asset.sync_source == "csv_import"
        and classify_monarch_account_label(asset.name or "") == AccountClass.CASH
    )


def _asset_to_account(
    asset: Asset,
    latest_balance: Decimal | None = None,
    latest_balance_date: date | datetime | None = None,
    *,
    today: date | None = None,
) -> AccountResponse:
    # Prefer ``AccountBalanceHistory`` (that's where the Wealthsimple
    # importer writes cash sub-balances). Fall back to
    # ``asset.current_price`` for manually-managed assets, which is
    # the old behaviour.
    # Wise API assets: balance lives on ``current_price`` only; ignore snapshot history
    # so Monarch/CSV rows cannot override with $0.
    if latest_balance is not None and not asset.is_wise_api_asset:
        balance = float(latest_balance)
        updated_at = latest_balance_date or asset.price_updated_at
        as_of = _as_date(latest_balance_date)
    else:
        balance = float(asset.current_price or Decimal("0"))
        updated_at = asset.price_updated_at
        # A manual entry or a live sync is true when it was written; an
        # imported balance without a dated snapshot has no known date.
        written_live = asset.is_wise_api_asset or _is_manual(asset)
        as_of = _as_date(asset.price_updated_at) if written_live else None
    return AccountResponse(
        id=f"asset:{asset.id}",
        name=asset.name,
        kind=_ASSET_KIND_MAP.get(asset.asset_type, "cash"),
        balance=balance,
        currency=(asset.currency or "CAD").upper(),
        institution=asset.institution,
        external_account_id=asset.external_account_id,
        source=asset.sync_source,
        updated_at=updated_at,
        balance_as_of=as_of,
        freshness=freshness_for(as_of, today or _today()),
    )


def _latest_balances_by_asset(db, asset_ids: list[int]) -> dict[int, tuple[Decimal, datetime]]:
    """Return ``{asset_id: (balance, as_of_date)}`` for the latest row.

    We pick the most recent ``AccountBalanceHistory`` row where the row
    currency matches the asset's own currency — that's the "native"
    balance the Accounts page cares about. USD sub-balances on a CAD
    retirement account feed the Holdings / Combined views, not the
    Accounts list.
    """
    if not asset_ids:
        return {}
    rows = db.execute(
        select(
            AccountBalanceHistory.asset_id,
            AccountBalanceHistory.balance,
            AccountBalanceHistory.as_of_date,
            AccountBalanceHistory.currency,
            Asset.currency.label("asset_currency"),
        )
        .join(Asset, Asset.id == AccountBalanceHistory.asset_id)
        .where(AccountBalanceHistory.asset_id.in_(asset_ids))
        .order_by(
            AccountBalanceHistory.asset_id.asc(),
            desc(AccountBalanceHistory.as_of_date),
        )
    ).all()

    latest: dict[int, tuple[Decimal, datetime]] = {}
    for asset_id, balance, as_of_date, row_ccy, asset_ccy in rows:
        if asset_id in latest:
            continue  # Already took the most-recent row for this asset.
        if (row_ccy or "").upper() != (asset_ccy or "").upper():
            continue  # Skip cross-currency sub-balances for the native view.
        latest[asset_id] = (balance, as_of_date)
    return latest


def _latest_liability_snapshots(db, liability_ids: list[int]) -> dict[int, tuple[Decimal, datetime]]:
    """Return ``{liability_id: (balance, recorded_at)}`` for each newest snapshot, in one query.

    ``liability_balance_history`` has no unique key per day, so several rows
    can share the newest timestamp; the last one written wins.
    """
    if not liability_ids:
        return {}
    newest = (
        select(
            LiabilityBalanceHistory.liability_id.label("liability_id"),
            func.max(LiabilityBalanceHistory.recorded_at).label("recorded_at"),
        )
        .where(LiabilityBalanceHistory.liability_id.in_(liability_ids))
        .group_by(LiabilityBalanceHistory.liability_id)
        .subquery()
    )
    rows = db.execute(
        select(
            LiabilityBalanceHistory.liability_id,
            LiabilityBalanceHistory.balance,
            LiabilityBalanceHistory.recorded_at,
        )
        .join(
            newest,
            and_(
                LiabilityBalanceHistory.liability_id == newest.c.liability_id,
                LiabilityBalanceHistory.recorded_at == newest.c.recorded_at,
            ),
        )
        .order_by(LiabilityBalanceHistory.id)
    ).all()
    return {liability_id: (balance, recorded_at) for liability_id, balance, recorded_at in rows}


def _liability_balance_as_of(balance: Decimal, snapshot: tuple[Decimal, datetime] | None) -> date | None:
    """Date of the newest snapshot, but only when it holds the balance being shown.

    Importers write ``current_balance`` and a dated snapshot together. When
    the newest snapshot holds another amount, the shown balance came from
    somewhere else and its date is unknown. ``balance_updated_at`` is the
    import time, so it is never used here.
    """
    if snapshot is None:
        return None
    snapshot_balance, recorded_at = snapshot
    if recorded_at is None or snapshot_balance is None or Decimal(snapshot_balance) != balance:
        return None
    return _as_date(recorded_at)


def _liability_to_account(
    liab: Liability,
    snapshot: tuple[Decimal, datetime] | None = None,
    *,
    today: date | None = None,
) -> AccountResponse:
    kind: AccountKind = _LIABILITY_KIND_MAP.get(liab.liability_type, "loan")
    balance = liab.current_balance or Decimal("0")
    as_of = _liability_balance_as_of(balance, snapshot)

    limit = liab.credit_limit if liab.credit_limit is not None and liab.credit_limit > 0 else None
    if limit is not None:
        # Computed from the balance on screen so the two always agree. An
        # overpaid card (negative balance) has more than its limit available.
        available: Decimal | None = limit - balance
        utilization: float | None = float(max(balance, Decimal("0")) / limit)
    else:
        available = liab.available_credit
        utilization = None

    return AccountResponse(
        id=f"liability:{liab.id}",
        name=liab.name,
        kind=kind,
        balance=float(balance),
        currency=(liab.currency or "CAD").upper(),
        institution=liab.institution,
        external_account_id=None,
        last4=liab.account_number_last4,
        source=None,
        updated_at=liab.balance_updated_at,
        balance_as_of=as_of,
        freshness=freshness_for(as_of, today or _today()),
        liability_type=liab.liability_type,
        credit_limit=_float(limit),
        available_credit=_float(available),
        utilization=utilization,
        apr=_float(liab.apr),
        minimum_payment=_float(liab.minimum_payment),
        fixed_payment=_float(liab.fixed_payment),
        next_payment_due=liab.next_payment_due,
        last_statement_balance=_float(liab.last_statement_balance),
        last_statement_date=liab.last_statement_date,
        original_principal=_float(liab.original_principal),
    )


def _roll_up_by_currency(accounts: list[AccountResponse]) -> dict[str, CurrencyTotals]:
    """Sum cash / debt per native currency.

    Always returns at least ``CAD`` and ``USD`` entries (zero-filled) so
    the frontend never needs to handle missing keys.
    """
    buckets: dict[str, dict[str, float]] = {
        "CAD": {"cash": 0.0, "debt": 0.0},
        "USD": {"cash": 0.0, "debt": 0.0},
    }
    for acc in accounts:
        bucket = buckets.setdefault(acc.currency, {"cash": 0.0, "debt": 0.0})
        if acc.kind in _CASH_KINDS:
            bucket["cash"] += acc.balance
        elif acc.kind in _DEBT_KINDS:
            bucket["debt"] += acc.balance
    return {
        ccy: CurrencyTotals(
            cash=vals["cash"],
            debt=vals["debt"],
            net=vals["cash"] - vals["debt"],
        )
        for ccy, vals in buckets.items()
    }


def _combine_totals(
    per_ccy: dict[str, CurrencyTotals],
    usd_cad_rate: Decimal | None,
) -> dict[str, CombinedTotals]:
    """Convert per-currency buckets into Combined CAD and Combined USD.

    When ``usd_cad_rate`` is missing (no BoC row yet), use
    ``DISPLAY_FALLBACK_USDCAD`` so combined totals are not all zeros; the
    API still marks FX metadata stale when a fallback was used.
    """
    cad_bucket = per_ccy.get("CAD") or CurrencyTotals(cash=0.0, debt=0.0, net=0.0)
    usd_bucket = per_ccy.get("USD") or CurrencyTotals(cash=0.0, debt=0.0, net=0.0)

    effective = usd_cad_rate if usd_cad_rate is not None and usd_cad_rate != 0 else DISPLAY_FALLBACK_USDCAD
    rate_f = float(effective)

    # USD -> CAD multiplies; CAD -> USD divides.
    usd_in_cad_cash = usd_bucket.cash * rate_f
    usd_in_cad_debt = usd_bucket.debt * rate_f
    cad_in_usd_cash = cad_bucket.cash / rate_f
    cad_in_usd_debt = cad_bucket.debt / rate_f

    combined_cad_cash = cad_bucket.cash + usd_in_cad_cash
    combined_cad_debt = cad_bucket.debt + usd_in_cad_debt
    combined_usd_cash = usd_bucket.cash + cad_in_usd_cash
    combined_usd_debt = usd_bucket.debt + cad_in_usd_debt

    return {
        "CAD": CombinedTotals(
            cash=combined_cad_cash,
            debt=combined_cad_debt,
            net=combined_cad_cash - combined_cad_debt,
            currency="CAD",
        ),
        "USD": CombinedTotals(
            cash=combined_usd_cash,
            debt=combined_usd_debt,
            net=combined_usd_cash - combined_usd_debt,
            currency="USD",
        ),
    }


def _asset_history(db, asset: Asset) -> list[BalancePoint]:
    """Dated balances in the asset's own currency, oldest first."""
    native = (asset.currency or "CAD").upper()
    rows = db.execute(
        select(
            AccountBalanceHistory.as_of_date,
            AccountBalanceHistory.balance,
            AccountBalanceHistory.currency,
        )
        .where(AccountBalanceHistory.asset_id == asset.id)
        .order_by(AccountBalanceHistory.as_of_date)
    ).all()
    return [
        BalancePoint(as_of=as_of, balance=float(balance))
        for as_of, balance, currency in rows
        if (currency or "").upper() == native
    ]


def _liability_history(db, liab: Liability) -> list[BalancePoint]:
    """Snapshots in the liability's currency, oldest first, the last one written per day."""
    rows = db.execute(
        select(LiabilityBalanceHistory.recorded_at, LiabilityBalanceHistory.balance)
        .where(LiabilityBalanceHistory.liability_id == liab.id)
        .order_by(LiabilityBalanceHistory.recorded_at, LiabilityBalanceHistory.id)
    ).all()
    by_day: dict[date, float] = {}
    for recorded_at, balance in rows:
        if recorded_at is None or balance is None:
            continue
        by_day[_as_date(recorded_at)] = float(balance)
    return [BalancePoint(as_of=day, balance=balance) for day, balance in by_day.items()]


@router.get("/", response_model=AccountsResponse)
async def list_accounts(db: DbSession) -> AccountsResponse:
    """Return every bank / credit / loan account known to the app."""
    today = _today()
    cash_assets = list(
        db.execute(select(Asset).where(Asset.is_liability.is_(False)).where(Asset.asset_type.in_(_CASH_ASSET_TYPES)))
        .scalars()
        .all()
    )

    # Legacy Monarch ``other`` rows that the classifier now calls cash
    # (see ``_is_listed_cash_asset``).
    seen_ids = {a.id for a in cash_assets}
    monarch_repair = (
        db.execute(
            select(Asset).where(
                Asset.is_liability.is_(False),
                Asset.asset_type == AssetType.OTHER,
                Asset.sync_source == "csv_import",
            )
        )
        .scalars()
        .all()
    )
    for a in monarch_repair:
        if a.id in seen_ids or not _is_listed_cash_asset(a):
            continue
        cash_assets.append(a)
        seen_ids.add(a.id)

    # Pre-fetch the latest balance per cash asset so the Accounts page
    # reflects the real ``AccountBalanceHistory`` value rather than the
    # (almost always empty) ``Asset.current_price`` column.
    latest_balances = _latest_balances_by_asset(db, [a.id for a in cash_assets])

    liabilities = db.execute(select(Liability).where(Liability.status == "active")).scalars().all()
    snapshots = _latest_liability_snapshots(db, [liab.id for liab in liabilities])

    accounts: list[AccountResponse] = [
        *(
            _asset_to_account(
                a,
                latest_balance=(lb := latest_balances.get(a.id)) and lb[0],
                latest_balance_date=lb[1] if lb else None,
                today=today,
            )
            for a in cash_assets
        ),
        *(_liability_to_account(liab, snapshots.get(liab.id), today=today) for liab in liabilities),
    ]
    accounts.sort(key=lambda a: (a.institution or "", a.name))

    # Warm the FX cache (no-op when today's rate is already cached) so
    # first-load combined totals aren't forced to wait on a later page
    # hit to populate the rate.
    latest_rate = fx_service.ensure_latest_rate_cached(db)
    db.commit()
    rate_value = latest_rate.rate if latest_rate is not None else None
    used_rate_fallback = rate_value is None

    totals_by_currency = _roll_up_by_currency(accounts)
    totals_combined = _combine_totals(totals_by_currency, rate_value)

    cad_bucket = totals_by_currency["CAD"]
    summary = AccountsSummary(
        total_cash=cad_bucket.cash,
        total_debt=cad_bucket.debt,
        net_cash=cad_bucket.net,
    )

    display_rate = rate_value if rate_value is not None else DISPLAY_FALLBACK_USDCAD
    fx_info = FxInfo(
        usd_cad_rate=float(display_rate),
        as_of_date=(latest_rate.as_of_date.isoformat() if latest_rate is not None else None),
        source=(
            "display_fallback_usdcad"
            if used_rate_fallback
            else (latest_rate.source if latest_rate is not None else None)
        ),
        is_stale=used_rate_fallback or (fx_service.is_stale(latest_rate) if latest_rate is not None else True),
    )

    return AccountsResponse(
        summary=summary,
        accounts=accounts,
        totals_by_currency=totals_by_currency,
        totals_combined=totals_combined,
        fx=fx_info,
    )


@router.get("/{kind}/{account_id}", response_model=AccountDetailResponse)
async def get_account(kind: str, account_id: int, db: DbSession) -> AccountDetailResponse:
    """One account from the list, with its balance history and latest transactions.

    ``kind`` is ``asset`` or ``liability``, the prefix of the list's ``id``.
    Only accounts the list shows are served: an investment asset or a closed
    liability is a 404, like an unknown id.
    """
    today = _today()
    if kind == "asset":
        asset = db.get(Asset, account_id)
        if asset is None or not _is_listed_cash_asset(asset):
            raise HTTPException(status_code=404, detail="Account not found")
        latest = _latest_balances_by_asset(db, [asset.id]).get(asset.id)
        account = _asset_to_account(
            asset,
            latest_balance=latest[0] if latest else None,
            latest_balance_date=latest[1] if latest else None,
            today=today,
        )
        history = _asset_history(db, asset)
    elif kind == "liability":
        liab = db.get(Liability, account_id)
        if liab is None or liab.status != "active":
            raise HTTPException(status_code=404, detail="Account not found")
        snapshot = _latest_liability_snapshots(db, [liab.id]).get(liab.id)
        account = _liability_to_account(liab, snapshot, today=today)
        history = _liability_history(db, liab)
    else:
        raise HTTPException(status_code=404, detail="Account not found")

    # Importers tag each transaction with the account's own name. An exact
    # match keeps "Savings" from also pulling in "High-interest savings".
    transactions = (
        db.execute(
            select(TransactionModel)
            .where(TransactionModel.account == account.name)
            .order_by(desc(TransactionModel.date), desc(TransactionModel.id))
            .limit(RECENT_TRANSACTIONS_LIMIT)
        )
        .scalars()
        .all()
    )
    return AccountDetailResponse(
        account=account,
        history=history,
        recent_transactions=[_db_to_response(tx) for tx in transactions],
    )
