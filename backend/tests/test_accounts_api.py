"""Accounts API: card details, balance dates, freshness and the account detail endpoint.

Every name and amount here is synthetic.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest

from backend.api.accounts import RECENT_TRANSACTIONS_LIMIT, STALE_AFTER_DAYS, freshness_for
from backend.db.models.account_balance_history import AccountBalanceHistory
from backend.db.models.asset import Asset, AssetType
from backend.db.models.liability import Liability, LiabilityBalanceHistory
from backend.db.models.transaction import Transaction

TODAY = datetime.now(UTC).date()


def _days_ago(days: int) -> date:
    return TODAY - timedelta(days=days)


def _at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _no_fx_fetch():
    """The list warms the FX cache from the Bank of Canada; tests stay offline."""
    with patch("backend.api.accounts.fx_service.ensure_latest_rate_cached", return_value=None):
        yield


def _card(db, **overrides) -> Liability:
    values = {
        "name": "Example Visa ****8813",
        "institution": "Example Bank",
        "account_number_last4": "8813",
        "liability_type": "credit_card",
        "currency": "CAD",
        "current_balance": Decimal("1250.00"),
        "credit_limit": Decimal("5000.00"),
        "apr": Decimal("0.1999"),
        "minimum_payment": Decimal("45.00"),
        "next_payment_due": TODAY + timedelta(days=12),
        "last_statement_balance": Decimal("1100.00"),
        "last_statement_date": _days_ago(18),
        "balance_updated_at": datetime.now(UTC),
    }
    values.update(overrides)
    card = Liability(**values)
    db.add(card)
    db.flush()
    return card


def _cash(db, name: str = "Everyday chequing", **overrides) -> Asset:
    values = {
        "symbol": f"DEMO-{name.upper().replace(' ', '-')}",
        "name": name,
        "asset_type": AssetType.BANK_CHECKING,
        "currency": "CAD",
        "institution": "Example Bank",
        "sync_source": "wealthsimple",
    }
    values.update(overrides)
    asset = Asset(**values)
    db.add(asset)
    db.flush()
    return asset


def _snapshot(db, liability: Liability, day: date, balance: str) -> None:
    db.add(
        LiabilityBalanceHistory(
            liability_id=liability.id,
            balance=Decimal(balance),
            recorded_at=_at(day),
            is_statement_balance=True,
        )
    )


def _balance(db, asset: Asset, day: date, balance: str, currency: str = "CAD") -> None:
    db.add(
        AccountBalanceHistory(
            asset_id=asset.id,
            as_of_date=day,
            balance=Decimal(balance),
            currency=currency,
            source="test",
        )
    )


def _listed(client, account_id: str) -> dict:
    body = client.get("/v1/accounts/").json()
    return next(a for a in body["accounts"] if a["id"] == account_id)


# --- freshness -------------------------------------------------------------


def test_freshness_turns_stale_only_after_the_threshold() -> None:
    today = date(2026, 3, 31)
    assert freshness_for(None, today) == "unknown"
    assert freshness_for(today, today) == "current"
    assert freshness_for(today - timedelta(days=STALE_AFTER_DAYS), today) == "current"
    assert freshness_for(today - timedelta(days=STALE_AFTER_DAYS + 1), today) == "stale"


# --- credit details --------------------------------------------------------


def test_list_returns_card_details_and_utilization(client, db) -> None:
    card = _card(db)
    _snapshot(db, card, _days_ago(3), "1250.00")
    db.commit()

    acc = _listed(client, f"liability:{card.id}")

    assert acc["kind"] == "credit"
    assert acc["liability_type"] == "credit_card"
    assert acc["credit_limit"] == 5000.0
    assert acc["available_credit"] == 3750.0
    assert acc["utilization"] == pytest.approx(0.25)
    assert acc["apr"] == pytest.approx(0.1999)
    assert acc["minimum_payment"] == 45.0
    assert acc["next_payment_due"] == (TODAY + timedelta(days=12)).isoformat()
    assert acc["last_statement_balance"] == 1100.0
    assert acc["last_statement_date"] == _days_ago(18).isoformat()
    assert acc["balance_as_of"] == _days_ago(3).isoformat()
    assert acc["freshness"] == "current"


@pytest.mark.parametrize(
    ("balance", "utilization", "available"),
    [
        ("-20.00", 0.0, 5020.0),  # overpaid: a credit balance uses none of the limit
        ("5500.00", 1.1, -500.0),  # over the limit: the real ratio, not capped
    ],
)
def test_utilization_floors_credit_balances_and_shows_over_limit(client, db, balance, utilization, available) -> None:
    card = _card(db, current_balance=Decimal(balance))
    db.commit()

    acc = _listed(client, f"liability:{card.id}")

    assert acc["utilization"] == pytest.approx(utilization)
    assert acc["available_credit"] == pytest.approx(available)


def test_card_without_a_limit_has_no_utilization(client, db) -> None:
    card = _card(db, credit_limit=None)
    db.commit()

    acc = _listed(client, f"liability:{card.id}")

    assert acc["credit_limit"] is None
    assert acc["utilization"] is None


# --- balance dates ---------------------------------------------------------


def test_card_as_of_is_the_snapshot_that_holds_the_shown_balance(client, db) -> None:
    matching = _card(db, name="Card A", current_balance=Decimal("300.00"))
    _snapshot(db, matching, _days_ago(80), "120.00")
    _snapshot(db, matching, _days_ago(50), "300.00")
    differing = _card(db, name="Card B", current_balance=Decimal("410.00"))
    _snapshot(db, differing, _days_ago(5), "395.00")
    undated = _card(db, name="Card C")
    db.commit()

    a = _listed(client, f"liability:{matching.id}")
    assert a["balance_as_of"] == _days_ago(50).isoformat()
    assert a["freshness"] == "stale"

    b = _listed(client, f"liability:{differing.id}")
    assert b["balance_as_of"] is None
    assert b["freshness"] == "unknown"

    # ``balance_updated_at`` is the import time, never the balance date.
    c = _listed(client, f"liability:{undated.id}")
    assert c["balance_as_of"] is None
    assert c["freshness"] == "unknown"
    assert c["updated_at"] is not None


def test_cash_as_of_is_the_history_row_shown_or_a_live_entry(client, db) -> None:
    imported = _cash(db, "Everyday chequing")
    _balance(db, imported, _days_ago(70), "900.00")
    _balance(db, imported, _days_ago(40), "1000.00")
    _balance(db, imported, _days_ago(10), "50.00", currency="USD")  # a sub-balance, not this account's own
    manual = _cash(
        db,
        "Cash envelope",
        asset_type=AssetType.CASH,
        sync_source="MANUAL",
        current_price=Decimal("80"),
        price_updated_at=_at(_days_ago(2)),
    )
    imported_without_history = _cash(
        db,
        "Imported savings",
        asset_type=AssetType.BANK_SAVINGS,
        sync_source="csv_import",
        current_price=Decimal("500"),
        price_updated_at=datetime.now(UTC),
    )
    db.commit()

    a = _listed(client, f"asset:{imported.id}")
    assert a["balance"] == 1000.0
    assert a["balance_as_of"] == _days_ago(40).isoformat()
    assert a["freshness"] == "current"

    m = _listed(client, f"asset:{manual.id}")
    assert m["balance_as_of"] == _days_ago(2).isoformat()
    assert m["freshness"] == "current"

    i = _listed(client, f"asset:{imported_without_history.id}")
    assert i["balance_as_of"] is None
    assert i["freshness"] == "unknown"


def test_list_query_count_does_not_grow_with_accounts(client, db, query_counter) -> None:
    def add_accounts(numbers: range) -> None:
        for n in numbers:
            card = _card(db, name=f"Card {n}")
            _snapshot(db, card, _days_ago(1), "1250.00")
            cash = _cash(db, f"Chequing {n}")
            _balance(db, cash, _days_ago(1), "10.00")
        db.commit()

    add_accounts(range(1))
    query_counter["statements"] = 0
    assert client.get("/v1/accounts/").status_code == 200
    with_one_each = query_counter["statements"]

    add_accounts(range(1, 6))
    query_counter["statements"] = 0
    assert client.get("/v1/accounts/").status_code == 200
    assert query_counter["statements"] == with_one_each


# --- detail endpoint -------------------------------------------------------


def test_detail_returns_cash_history_in_the_account_currency_oldest_first(client, db) -> None:
    chequing = _cash(db)
    _balance(db, chequing, _days_ago(40), "1000.00")
    _balance(db, chequing, _days_ago(70), "900.00")
    _balance(db, chequing, _days_ago(10), "50.00", currency="USD")
    db.commit()

    body = client.get(f"/v1/accounts/asset/{chequing.id}").json()

    assert body["account"]["id"] == f"asset:{chequing.id}"
    assert body["account"]["balance"] == 1000.0
    assert body["history"] == [
        {"as_of": _days_ago(70).isoformat(), "balance": 900.0},
        {"as_of": _days_ago(40).isoformat(), "balance": 1000.0},
    ]


def test_detail_card_history_keeps_the_last_snapshot_of_each_day(client, db) -> None:
    card = _card(db, current_balance=Decimal("1050.00"))
    day = _days_ago(20)
    _snapshot(db, card, _days_ago(50), "800.00")
    db.add(LiabilityBalanceHistory(liability_id=card.id, balance=Decimal("1000.00"), recorded_at=_at(day)))
    db.add(
        LiabilityBalanceHistory(
            liability_id=card.id,
            balance=Decimal("1050.00"),
            recorded_at=_at(day) + timedelta(hours=5),
        )
    )
    db.commit()

    body = client.get(f"/v1/accounts/liability/{card.id}").json()

    assert body["account"]["utilization"] == pytest.approx(0.21)
    assert body["account"]["balance_as_of"] == day.isoformat()
    assert body["history"] == [
        {"as_of": _days_ago(50).isoformat(), "balance": 800.0},
        {"as_of": day.isoformat(), "balance": 1050.0},
    ]


def test_detail_lists_recent_transactions_for_the_exact_account_name(client, db) -> None:
    savings = _cash(db, "Savings", asset_type=AssetType.BANK_SAVINGS)

    def tx(account: str, days_ago: int, description: str) -> None:
        db.add(
            Transaction(
                description=description,
                amount=Decimal("-10.00"),
                currency="CAD",
                type="expense",
                date=_at(_days_ago(days_ago)),
                account=account,
            )
        )

    for n in range(RECENT_TRANSACTIONS_LIMIT + 5):
        tx("Savings", n, f"Synthetic purchase {n}")
    tx("High-interest savings", 0, "Another account's purchase")
    db.commit()

    txs = client.get(f"/v1/accounts/asset/{savings.id}").json()["recent_transactions"]

    assert len(txs) == RECENT_TRANSACTIONS_LIMIT
    assert txs[0]["description"] == "Synthetic purchase 0"
    assert {t["account"] for t in txs} == {"Savings"}


@pytest.mark.parametrize(
    "path",
    ["/v1/accounts/asset/999", "/v1/accounts/liability/999", "/v1/accounts/holding/1"],
)
def test_detail_is_404_for_unknown_accounts(client, path) -> None:
    assert client.get(path).status_code == 404


def test_detail_does_not_serve_investments_or_closed_accounts(client, db) -> None:
    etf = Asset(symbol="DEMO-ETF", name="Equity ETF (demo)", asset_type=AssetType.ETF, currency="CAD")
    db.add(etf)
    closed = _card(db, name="Closed card", status="closed")
    db.commit()

    assert client.get(f"/v1/accounts/asset/{etf.id}").status_code == 404
    assert client.get(f"/v1/accounts/liability/{closed.id}").status_code == 404
