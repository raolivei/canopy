"""Integration tests for the Wealthsimple CSV importer.

Uses an in-memory SQLite DB with ``ARRAY``/``JSONB`` columns compiled to
``TEXT``/``JSON`` (see ``conftest.py``). Only exercises the importer's
pure ingestion logic - the FastAPI layer is not involved here.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from backend.db.base import Base
from backend.db.models.account_balance_history import AccountBalanceHistory
from backend.db.models.asset import Asset
from backend.db.models.imported_event import ImportedEvent
from backend.db.models.liability import Liability, LiabilityBalanceHistory
from backend.db.models.lot import Lot
from backend.db.models.transaction import Transaction
from backend.services.wealthsimple.importer import WealthsimpleImporter

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def db() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        yield session


# Minimal synthetic CSVs (no PII)


TFSA_CSV = (
    '"date","transaction","description","amount","balance","currency"\n'
    '"2025-12-02","DIV","ZAG - BMO Aggregate Bond Index ETF: Cash dividend distribution, received on 2025-12-02, record date of 2025-11-26","3.97","3.97","CAD"\n'
    '"2025-12-10","BUY","QCN - Mackenzie Canadian Equity Index ETF Series E: Bought 0.2994 shares at $191.55 per share (executed at 2025-12-10)","-57.35","-53.38","CAD"\n'
    '"2025-12-31","FEE","Management fees for period 2025-12-01 to 2025-12-31 (executed at 2025-12-31)","-5.00","-58.38","CAD"\n'
)


CHEQUING_CSV = (
    '"date","transaction","description","amount","balance","currency"\n'
    '"2025-12-12","AFT_IN","Direct deposit from Example Employer","4000.00","4000.00","CAD"\n'
    '"2025-12-22","EFTOUT","Withdrawal","-1000.00","3000.00","CAD"\n'
)

# Shape-A codes SPEND (cash debit) and TRFINTF (registered transfer in) — no rows_unknown
REGISTERED_CSV = (
    '"date","transaction","description","amount","balance","currency"\n'
    '"2026-02-01","TRFINTF","Tax-free transfer in","500.00","500.00","CAD"\n'
    '"2026-02-02","SPEND","Merchant","-12.34","487.66","CAD"\n'
)


CC_CSV = (
    '"transaction_date","post_date","type","details","amount","currency"\n'
    '"2025-12-10","2025-12-11","Purchase","AMAZON* B22LL3VV1","16.25","CAD"\n'
    '"2025-12-20","2025-12-20","Refund initiated","AMAZON* B286203X2","-10.00","CAD"\n'
)


LOC_CSV = (
    '"date","transaction","description","amount","balance","currency"\n'
    '"2026-03-08","TRFOUTTF","Tax-free money transfer out of the account","-2000.00","1000.00","CAD"\n'
    '"2026-03-17","TRFOUTTF","Tax-free money transfer out of the account","-1000.00","0.00","CAD"\n'
)


DIRECT_INDEXING_CSV = (
    '"date","transaction","description","amount","balance","currency"\n'
    '"2026-03-04","BUY","CRM - Salesforce Inc.: Bought 0.0371 shares at $192.11 per share (executed at 2026-03-03)","-9.75","-9.75","CAD"\n'
)


def _tfsa_file() -> tuple[str, str]:
    return (
        "TFSA-monthly-statement-transactions-TEST000004CAD-2025-12-01.csv",
        TFSA_CSV,
    )


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def test_tfsa_creates_account_asset_and_transactions(db: Session) -> None:
    WealthsimpleImporter(db).ingest([_tfsa_file()])
    db.commit()

    asset = db.execute(select(Asset).where(Asset.symbol == "WS:TEST000004CAD")).scalar_one()
    assert asset.name == "TFSA"
    assert asset.sync_source == "wealthsimple"
    assert asset.asset_type.value == "retirement_tfsa"

    tx_count = db.execute(select(Transaction)).scalars().all()
    assert len(tx_count) == 3


def test_buy_row_creates_lot_and_ticker_asset(db: Session) -> None:
    WealthsimpleImporter(db).ingest([_tfsa_file()])
    db.commit()

    ticker_asset = db.execute(select(Asset).where(Asset.symbol == "QCN.TO")).scalar_one()
    lots = db.execute(select(Lot).where(Lot.asset_id == ticker_asset.id)).scalars().all()
    assert len(lots) == 1
    assert lots[0].quantity == Decimal("0.2994")
    assert lots[0].price_per_unit == Decimal("191.55")


def test_shape_a_spend_and_trfintf_are_known_kinds(db: Session) -> None:
    summary = WealthsimpleImporter(db).ingest(
        [
            (
                "TFSA-monthly-statement-transactions-TEST000004CAD-2026-02-01.csv",
                REGISTERED_CSV,
            )
        ]
    )
    db.commit()
    assert summary.files[0].rows_unknown == 0
    assert summary.files[0].by_kind.get("spend") == 1
    assert summary.files[0].by_kind.get("transfer_in") == 1


def test_chequing_file_creates_bank_asset(db: Session) -> None:
    WealthsimpleImporter(db).ingest(
        [
            (
                "Chequing-monthly-statement-transactions-TEST000011CAD-2025-12-01.csv",
                CHEQUING_CSV,
            )
        ]
    )
    db.commit()
    asset = db.execute(select(Asset).where(Asset.symbol == "WS:TEST000011CAD")).scalar_one()
    assert asset.asset_type.value == "bank_checking"


def test_credit_card_creates_liability_and_running_balance(db: Session) -> None:
    WealthsimpleImporter(db).ingest([("credit-card-statement-transactions-2025-12-01.csv", CC_CSV)])
    db.commit()

    liab = db.execute(select(Liability).where(Liability.institution == "Wealthsimple")).scalar_one()
    assert liab.liability_type == "credit_card"
    # 16.25 - 10.00 = 6.25 delta against opening_balance=0
    assert liab.current_balance == Decimal("6.25")


def test_loc_creates_liability_and_uses_balance_column(db: Session) -> None:
    WealthsimpleImporter(db).ingest(
        [
            (
                "Portfolio line of credit-monthly-statement-transactions-TEST000003CAD-2026-03-01.csv",
                LOC_CSV,
            )
        ]
    )
    db.commit()
    liab = db.execute(select(Liability).where(Liability.liability_type == "line_of_credit")).scalar_one()
    # The LOC's final balance column reads 0.00 (all transferred out)
    assert liab.current_balance == Decimal("0.00")
    snapshots = db.execute(select(LiabilityBalanceHistory)).scalars().all()
    assert len(snapshots) >= 1


def test_direct_indexing_is_skipped(db: Session) -> None:
    summary = WealthsimpleImporter(db).ingest(
        [
            (
                "Direct Indexing-monthly-statement-transactions-TEST000013CAD-2026-03-01.csv",
                DIRECT_INDEXING_CSV,
            )
        ]
    )
    db.commit()
    assert summary.files[0].skipped is True
    # Nothing was written
    assert db.execute(select(Asset)).scalars().all() == []
    assert db.execute(select(Transaction)).scalars().all() == []
    assert db.execute(select(Lot)).scalars().all() == []


# ---------------------------------------------------------------------------
# End-of-statement snapshots
# ---------------------------------------------------------------------------


def test_tfsa_end_of_statement_snapshot_matches_last_row(db: Session) -> None:
    WealthsimpleImporter(db).ingest([_tfsa_file()])
    db.commit()
    snap = db.execute(select(AccountBalanceHistory)).scalars().all()
    assert len(snap) == 1
    # Statement's last row balance was -58.38; snapshot as_of = last day of Dec 2025
    assert snap[0].balance == Decimal("-58.38")
    assert snap[0].as_of_date.isoformat() == "2025-12-31"


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


def test_reimporting_same_file_writes_no_new_rows(db: Session) -> None:
    importer = WealthsimpleImporter(db)
    importer.ingest([_tfsa_file()])
    db.commit()

    tx_before = len(db.execute(select(Transaction)).scalars().all())
    events_before = len(db.execute(select(ImportedEvent)).scalars().all())

    # Fresh importer instance: no in-memory cache, must rely on the DB ledger
    importer2 = WealthsimpleImporter(db)
    summary = importer2.ingest([_tfsa_file()])
    db.commit()

    tx_after = len(db.execute(select(Transaction)).scalars().all())
    events_after = len(db.execute(select(ImportedEvent)).scalars().all())

    assert tx_after == tx_before
    assert events_after == events_before
    assert summary.files[0].rows_duplicate == summary.files[0].rows_seen


# ---------------------------------------------------------------------------
# Multi-file: full net-worth picture from one drop
# ---------------------------------------------------------------------------


def test_multi_file_drop_classifies_all_three(db: Session) -> None:
    summary = WealthsimpleImporter(db).ingest(
        [
            _tfsa_file(),
            (
                "Chequing-monthly-statement-transactions-TEST000011CAD-2025-12-01.csv",
                CHEQUING_CSV,
            ),
            ("credit-card-statement-transactions-2025-12-01.csv", CC_CSV),
        ]
    )
    db.commit()

    kinds = [f.meta.account_class.value for f in summary.files]
    assert set(kinds) == {"investment", "cash", "debt"}
    assert summary.transactions_added > 0
    assert summary.account_snapshots_added >= 1
    assert summary.liability_snapshots_added >= 1


# ---------------------------------------------------------------------------
# Trade ledger (#155). Synthetic rows only.
# ---------------------------------------------------------------------------

from datetime import date  # noqa: E402

from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent  # noqa: E402
from backend.services.ledger.loader import compute_ledger  # noqa: E402

D = Decimal


SYNTHETIC_TFSA = "TFSA-monthly-statement-transactions-TEST000008CAD-2025-12-01.csv"


def _synthetic_tfsa() -> tuple[str, str]:
    return (SYNTHETIC_TFSA, TFSA_CSV)


def _events(db: Session) -> list[tuple]:
    rows = db.execute(
        select(TradeEvent, InvestmentAccount.label, Asset.symbol)
        .join(InvestmentAccount, InvestmentAccount.id == TradeEvent.account_id)
        .outerjoin(Asset, Asset.id == TradeEvent.asset_id)
        .order_by(TradeEvent.date, TradeEvent.id)
    ).all()
    return [
        (label, e.type, symbol, e.quantity, e.price, e.amount, e.fees, e.currency, e.fx_rate_to_cad)
        for e, label, symbol in rows
    ]


def test_investment_rows_become_ledger_events(db: Session) -> None:
    summary = WealthsimpleImporter(db).ingest([_synthetic_tfsa()])
    db.commit()

    account = db.execute(select(InvestmentAccount)).scalar_one()
    statement_asset = db.execute(select(Asset).where(Asset.symbol == "WS:TEST000008CAD")).scalar_one()
    assert (account.label, account.account_type, account.broker) == ("Wealthsimple TFSA", "tfsa", "wealthsimple")
    assert account.asset_id == statement_asset.id
    # 0.2994 x 191.55 = 57.35007 against 57.35 paid: cent rounding, not a negative fee, so fees are 0.
    assert _events(db) == [
        ("Wealthsimple TFSA", "DIV", "ZAG.TO", None, None, D("3.97"), D("0"), "CAD", None),
        ("Wealthsimple TFSA", "BUY", "QCN.TO", D("0.2994"), D("191.55"), None, D("0"), "CAD", None),
        ("Wealthsimple TFSA", "FEE", None, None, None, D("5.00"), D("0"), "CAD", None),
    ]
    # Canadian listings get their market suffix, as in the trade CSV, so both land in one ACB pool.
    assert db.execute(select(Asset.currency).where(Asset.symbol == "QCN.TO")).scalar_one() == "CAD"
    assert db.execute(select(Asset).where(Asset.symbol == "QCN")).first() is None
    assert summary.ledger_events_added == 3 and summary.files[0].ledger_events_added == 3
    position = compute_ledger(db).positions[0]
    assert (position.asset, position.cost) == ("QCN.TO", D("57.35007"))


FX_CSV = (
    '"date","transaction","description","amount","balance","currency"\n'
    '"2026-03-04","BUY","ABC - Sample Corp: Bought 2.0000 shares at $100.00 per share (executed at 2026-03-03), FX Rate: 1.4000","-282.80","-282.80","CAD"\n'
    '"2026-03-20","SELL","ABC - Sample Corp: Sold 1.0000 shares at $110.00 per share (executed at 2026-03-19), FX Rate: 1.4000","152.46","-130.34","CAD"\n'
    '"2026-03-25","SELL","Not a trade description the parser knows","10.00","-120.34","CAD"\n'
)


def test_us_trades_settled_in_cad_are_recorded_in_usd(db: Session) -> None:
    summary = WealthsimpleImporter(db).ingest(
        [("TFSA-monthly-statement-transactions-TEST000008CAD-2026-03-01.csv", FX_CSV)]
    )
    db.commit()

    # Buy: 282.80 CAD / 1.40 = 202.00 USD for 200.00 of shares, so 2.00 USD of fees.
    # Sell: 152.46 CAD / 1.40 = 108.90 USD for 110.00 of shares, so 1.10 USD of fees.
    assert _events(db) == [
        ("Wealthsimple TFSA", "BUY", "ABC", D("2"), D("100"), None, D("2"), "USD", D("1.4")),
        ("Wealthsimple TFSA", "SELL", "ABC", D("1"), D("110"), None, D("1.1"), "USD", D("1.4")),
    ]
    sale = compute_ledger(db).realized[0]
    assert (sale.proceeds, sale.cost, sale.gain) == (D("108.9"), D("101"), D("7.9"))
    event = db.execute(select(TradeEvent).where(TradeEvent.type == "BUY")).scalar_one()
    assert (event.date, event.settlement_date) == (date(2026, 3, 3), date(2026, 3, 4))
    assert db.execute(select(Asset.currency).where(Asset.symbol == "ABC")).scalar_one() == "USD"
    assert summary.files[0].warnings == [
        "SELL on 2026-03-25 wasn't understood, so it is not in the trade ledger. Add it with the trade CSV."
    ]


def test_in_kind_moves_between_wealthsimple_accounts_keep_their_cost(db: Session) -> None:
    out_file = (
        "TFSA-monthly-statement-transactions-TEST000008CAD-2026-01-01.csv",
        '"date","transaction","description","amount","balance","currency"\n'
        '"2026-01-05","BUY","XYZ - Sample ETF: Bought 10.0000 shares at $20.00 per share (executed at 2026-01-05)","-200.00","-200.00","CAD"\n'
        '"2026-01-20","TRFOUTTF","XYZ - Sample ETF: Tax-free transfer of 10.0000 shares out of the account (executed at 2026-01-20)","0.00","-200.00","CAD"\n',
    )
    in_file = (
        "TFSA Long-monthly-statement-transactions-TEST000007CAD-2026-01-01.csv",
        '"date","transaction","description","amount","balance","currency"\n'
        '"2026-01-20","TRFINTF","XYZ - Sample ETF: Tax-free transfer of 10.0000 shares into the account (executed at 2026-01-20)","0.00","0.00","CAD"\n',
    )
    WealthsimpleImporter(db).ingest([in_file, out_file])
    db.commit()

    result = compute_ledger(db)
    assert result.flags == ()
    [position] = result.positions
    assert (position.account.key, position.quantity, position.cost) == ("Wealthsimple TFSA Long", D("10"), D("200"))
    assert position.asset == "XYZ.TO"
    assert position.first_acquired == date(2026, 1, 5)


def test_reimporting_backfills_the_ledger_without_new_transactions(db: Session) -> None:
    WealthsimpleImporter(db).ingest([_synthetic_tfsa()])
    db.commit()
    db.query(TradeEvent).delete()  # as if the statements were imported before the ledger existed
    db.commit()
    transactions = db.query(Transaction).count()

    again = WealthsimpleImporter(db).ingest([_synthetic_tfsa()])
    db.commit()
    assert again.ledger_events_added == 3 and again.transactions_added == 0
    assert db.query(Transaction).count() == transactions

    third = WealthsimpleImporter(db).ingest([_synthetic_tfsa()])
    db.commit()
    assert third.ledger_events_added == 0 and db.query(TradeEvent).count() == 3


def test_cash_accounts_stay_out_of_the_ledger_and_assumed_types_are_reported(db: Session) -> None:
    WealthsimpleImporter(db).ingest(
        [("Chequing-monthly-statement-transactions-TEST000005CAD-2025-12-01.csv", CHEQUING_CSV)]
    )
    assert db.query(InvestmentAccount).count() == 0

    emerging = WealthsimpleImporter(db).ingest(
        [("Emerging -monthly-statement-transactions-TEST000006CAD-2026-03-01.csv", TFSA_CSV)]
    )
    account = db.execute(select(InvestmentAccount)).scalar_one()
    assert account.account_type == "non_registered"
    assert emerging.files[0].warnings == [
        f"{account.label} was added to the trade ledger as a taxable account. If it is registered, "
        "change its type so it stays out of the tax pool."
    ]


def test_one_acb_pool_for_a_security_from_wealthsimple_and_the_trade_csv(db: Session) -> None:
    from backend.services.ledger.csv_import import TradeCsvImporter

    # QCN.TO bought in a Wealthsimple non-registered account and, per the CSV, at another broker.
    WealthsimpleImporter(db).ingest(
        [("Emerging -monthly-statement-transactions-TEST000006CAD-2025-12-01.csv", TFSA_CSV)]
    )
    TradeCsvImporter(db).commit(
        "date,account,broker,account_type,type,ticker,quantity,price,currency\n"
        "2025-12-15,NR-X,broker-x,non_registered,BUY,QCN.TO,1,200,CAD\n"
    )
    db.commit()

    result = compute_ledger(db)
    assert [(p.asset, p.quantity) for p in result.pools if p.asset.startswith("QCN")] == [("QCN.TO", D("1.2994"))]
    assert [lot.asset.symbol for lot in db.query(Lot)] == ["QCN.TO"]
    account = db.execute(select(InvestmentAccount).where(InvestmentAccount.broker == "wealthsimple")).scalar_one()
    assert account.label == "Wealthsimple Emerging"


def test_a_label_taken_by_another_account_gets_the_account_suffix(db: Session) -> None:
    db.add(InvestmentAccount(label="Wealthsimple TFSA", broker="elsewhere", account_type="tfsa"))
    db.commit()
    WealthsimpleImporter(db).ingest([_synthetic_tfsa()])
    labels = sorted(a.label for a in db.query(InvestmentAccount))
    assert labels == ["Wealthsimple TFSA", "Wealthsimple TFSA 0008"]
