"""Ledger positions, gains and income, manual entry and corrections, and broker writers (#155).

Synthetic data only. Expected values are worked out by hand from ``examples/trades.csv``:

========  ========  ========  ==============  =============  ==========
account   ticker    units     cost            cost CAD       price
========  ========  ========  ==============  =============  ==========
NR-B      XYZ.TO    10.1      254.975 CAD     254.975        30 CAD
TFSA-1    XYZ.TO    20        510 CAD         510            30 CAD
NR-A      ABC       5         600 USD         864 (x1.44)    130 USD
BR-1      SAMP3.SA  150       4890 BRL        1199.925       40 BRL
CRYPTO-1  TOKEN     0.05      3015 CAD        3015           70000 CAD
========  ========  ========  ==============  =============  ==========

With USDCAD 1.40 and BRLCAD 0.25, market values in CAD are 303, 600, 910, 1500 and 3500.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path

import pytest

from backend.db.models.asset import Asset, AssetType
from backend.db.models.fx_rate import FxRate
from backend.db.models.price_history import PriceHistory
from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent
from backend.services import fx as fx_service
from backend.services.ledger.csv_import import TradeCsvImporter
from backend.services.ledger.positions import value
from backend.services.ledger.writer import LedgerWriter
from backend.services.questrade_integration import (
    QuestradeAccount,
    QuestradePosition,
    ledger_account_type,
    record_opening_positions,
)

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "trades.csv"
TODAY = date(2026, 1, 5)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def offline(url: str) -> dict:
        raise OSError(f"network disabled in tests: {url}")

    monkeypatch.setattr(fx_service, "_default_http_get", offline)


@pytest.fixture
def ledger(db):
    TradeCsvImporter(db).commit(EXAMPLE.read_text())
    prices = {"XYZ.TO": "30", "ABC": "130", "SAMP3.SA": "40", "TOKEN": "70000"}
    for asset in db.query(Asset):
        asset.current_price = D(prices[asset.symbol])
        asset.price_updated_at = datetime(2026, 1, 5, 21, 0, tzinfo=UTC)
    db.add_all(
        [
            FxRate(pair="USDCAD", as_of_date=date(2026, 1, 2), rate=D("1.40"), source="bank_of_canada"),
            FxRate(pair="BRLCAD", as_of_date=date(2026, 1, 2), rate=D("0.25"), source="bank_of_canada"),
        ]
    )
    db.commit()
    return db


def _rows(valuation) -> list[tuple]:
    return [(r.account, r.ticker, r.market_value_cad, r.cost_cad, r.unrealized_gain_cad) for r in valuation.rows]


def test_account_view_values_each_holding(ledger) -> None:
    v = value(ledger, view="account", today=TODAY)

    assert _rows(v) == [
        ("CRYPTO-1", "TOKEN", D("3500"), D("3015"), D("485")),
        ("BR-1", "SAMP3.SA", D("1500"), D("1199.925"), D("300.075")),
        ("NR-A", "ABC", D("910"), D("864"), D("46")),
        ("TFSA-1", "XYZ.TO", D("600"), D("510"), D("90")),
        ("NR-B", "XYZ.TO", D("303"), D("254.975"), D("48.025")),
    ]
    abc = v.rows[2]
    assert (abc.currency, abc.market_value, abc.cost, abc.unrealized_gain, abc.average_cost) == (
        "USD",
        D("650"),
        D("600"),
        D("50"),
        D("120"),
    )
    assert (abc.price, abc.price_as_of, abc.broker, abc.registered) == (D("130"), TODAY, "broker-a", False)
    assert v.rows[3].registered is True
    assert v.totals == {
        "market_value_cad": D("6813"),
        "cost_cad": D("5843.9"),
        "unrealized_gain_cad": D("969.1"),
        "unrealized_pct": D("969.1") / D("5843.9"),
        "complete": True,
    }
    assert v.rows[0].weight == D("3500") / D("6813")
    assert [(r.currency, r.rate, r.as_of) for r in v.rates] == [
        ("BRL", D("0.25"), date(2026, 1, 2)),
        ("USD", D("1.40"), date(2026, 1, 2)),
    ]
    assert v.flags == ()


def test_tax_view_values_the_acb_pools(ledger) -> None:
    v = value(ledger, view="tax", today=TODAY)
    # The TFSA's XYZ.TO is not in the pool.
    assert _rows(v) == [
        (None, "TOKEN", D("3500"), D("3015"), D("485")),
        (None, "SAMP3.SA", D("1500"), D("1199.925"), D("300.075")),
        (None, "ABC", D("910"), D("864"), D("46")),
        (None, "XYZ.TO", D("303"), D("254.975"), D("48.025")),
    ]
    assert v.totals["market_value_cad"] == D("6213") and v.totals["unrealized_gain_cad"] == D("879.1")


def test_a_past_date_uses_that_days_ledger_and_closes(ledger) -> None:
    xyz = ledger.query(Asset).filter_by(symbol="XYZ.TO").one()
    ledger.add_all(
        [
            PriceHistory(asset_id=xyz.id, price=D("52"), fetched_at=datetime(2025, 3, 28, 21, 0, tzinfo=UTC)),
            PriceHistory(asset_id=xyz.id, price=D("60"), fetched_at=datetime(2025, 4, 15, 21, 0, tzinfo=UTC)),
        ]
    )
    ledger.commit()

    v = value(ledger, view="account", as_of=date(2025, 3, 31), today=TODAY)

    held = {(r.account, r.ticker): r for r in v.rows}
    # By 2025-03-31 NR-A holds 10.1 XYZ.TO (10 bought with 4.95 of fees, 0.1 reinvested) and BR-1 100 SAMP3.SA.
    nr_a = held[("NR-A", "XYZ.TO")]
    assert (nr_a.quantity, nr_a.cost, nr_a.price, nr_a.price_as_of) == (
        D("10.1"),
        D("509.95"),
        D("52"),
        date(2025, 3, 28),
    )
    assert nr_a.market_value_cad == D("525.2")
    assert held[("BR-1", "SAMP3.SA")].quantity == D("100")
    assert ("CRYPTO-1", "TOKEN") not in held  # bought in April
    # No close on record for the others: unknown, and the totals say so.
    assert held[("NR-A", "ABC")].market_value is None
    assert v.totals["complete"] is False and v.totals["unrealized_gain_cad"] is None


def test_positions_realized_and_income_endpoints(client, ledger) -> None:
    positions = client.get("/v1/portfolio/positions", params={"view": "tax"}).json()
    assert positions["view"] == "tax" and positions["source"] == "Trade ledger"
    assert [p["ticker"] for p in positions["positions"]] == ["TOKEN", "SAMP3.SA", "ABC", "XYZ.TO"]
    assert positions["totals"]["complete"] is True and positions["flags"] == []
    assert client.get("/v1/portfolio/positions", params={"view": "lots"}).status_code == 422

    account = client.get("/v1/portfolio/realized").json()
    assert [(r["account"], r["ticker"], r["gain"]) for r in account["realized"]] == [
        ("BR-1", "SAMP3.SA", 360.0),
        ("NR-B", "XYZ.TO", 53.175),
    ]
    tax = client.get("/v1/portfolio/realized", params={"view": "tax", "year": 2025}).json()
    assert tax["gains_cad_by_year"] == {"2025": 170.6}
    assert [r["kind"] for r in tax["realized"]] == ["sale", "sale"]
    assert client.get("/v1/portfolio/realized", params={"view": "tax", "year": 2024}).json()["realized"] == []

    income = client.get("/v1/portfolio/income", params={"year": 2025}).json()
    assert (income["total_cad"], income["complete"], len(income["dividends"])) == (5.0, True, 1)


# ---------------------------------------------------------------------------
# Manual entry and corrections
# ---------------------------------------------------------------------------


def _manual(**values) -> dict:
    return {
        "date": "2025-03-03",
        "account": "NR-M",
        "broker": "broker-m",
        "account_type": "non_registered",
        "currency": "CAD",
        **values,
    }


def test_a_manual_event_is_checked_like_a_csv_row_and_can_be_fixed(client, db) -> None:
    created = client.post("/v1/ledger/events", json=_manual(type="TRANSFER_IN", ticker="QRS.TO", quantity="40"))
    assert created.status_code == 201
    body = created.json()
    assert body["warnings"] == ["No transfer_id and no price: the cost of these units is unknown until you add one."]
    assert body["event"]["source"] == "manual" and body["event"]["account"] == "NR-M"
    flags = client.get("/v1/portfolio/positions").json()["flags"]
    assert [f["code"] for f in flags] == ["missing_cost_basis"]

    fixed = client.patch(
        f"/v1/ledger/events/{body['event']['id']}", json={"price": "20", "notes": "From the old broker"}
    )
    assert fixed.status_code == 200 and fixed.json()["price"] == 20.0
    position = client.get("/v1/portfolio/positions").json()["positions"][0]
    assert (position["cost"], position["flags"]) == (800.0, [])

    # The same trade entered again is a second event, as asked.
    again = client.post("/v1/ledger/events", json=_manual(type="BUY", ticker="QRS.TO", quantity="1", price="20"))
    again2 = client.post("/v1/ledger/events", json=_manual(type="BUY", ticker="QRS.TO", quantity="1", price="20"))
    assert again.status_code == again2.status_code == 201
    assert db.query(TradeEvent).count() == 3

    refused = client.post("/v1/ledger/events", json=_manual(type="BUY", ticker="QRS.TO", quantity="1"))
    assert (refused.status_code, refused.json()["detail"]) == (422, ["BUY needs a price."])
    bad_rate = client.patch(f"/v1/ledger/events/{body['event']['id']}", json={"fx_rate_to_cad": "1.3"})
    assert (bad_rate.status_code, bad_rate.json()["detail"]) == (
        422,
        ["A CAD event can't have an fx_rate other than 1."],
    )
    too_early = client.patch(f"/v1/ledger/events/{body['event']['id']}", json={"settlement_date": "2025-03-01"})
    assert too_early.status_code == 422

    assert client.delete(f"/v1/ledger/events/{again.json()['event']['id']}").status_code == 204
    assert db.query(TradeEvent).count() == 2


def test_broker_events_are_corrected_not_deleted(client, db) -> None:
    writer = LedgerWriter(db, "wealthsimple")
    account = writer.account(label="Wealthsimple TFSA", broker="wealthsimple", account_type="tfsa")
    writer.add(source_ref="r1", account=account, type="DEPOSIT", on=date(2025, 1, 2), amount=D("100"), currency="CAD")
    db.commit()
    event = db.query(TradeEvent).one()
    response = client.delete(f"/v1/ledger/events/{event.id}")
    assert response.status_code == 409
    assert "would come back on the next import" in response.json()["detail"]


def test_account_corrections(client, db) -> None:
    db.add_all(
        [
            InvestmentAccount(label="Emerging", broker="wealthsimple", account_type="non_registered"),
            InvestmentAccount(label="Other", broker="b", account_type="tfsa"),
        ]
    )
    db.commit()
    emerging = db.query(InvestmentAccount).filter_by(label="Emerging").one()

    changed = client.patch(f"/v1/ledger/accounts/{emerging.id}", json={"account_type": "TFSA"})
    assert (changed.status_code, changed.json()["registered"]) == (200, True)
    assert client.patch(f"/v1/ledger/accounts/{emerging.id}", json={"account_type": "margin"}).status_code == 422
    assert client.patch(f"/v1/ledger/accounts/{emerging.id}", json={"label": "Other"}).status_code == 409
    assert client.patch("/v1/ledger/accounts/999", json={"label": "x"}).status_code == 404


# ---------------------------------------------------------------------------
# Questrade and prices
# ---------------------------------------------------------------------------


def _position(symbol: str, quantity: str, average: str | None, symbol_id: int) -> QuestradePosition:
    return QuestradePosition(
        symbol_id=symbol_id,
        symbol=symbol,
        open_quantity=D(quantity),
        current_market_value=None,
        current_price=None,
        average_entry_price=D(average) if average else None,
        open_pnl=None,
        closed_pnl=None,
    )


def test_questrade_positions_open_the_ledger_once(db) -> None:
    account = QuestradeAccount(
        number="00001234", type="TFSA", status="Active", is_primary=True, is_billing=True, client_account_type=""
    )
    currencies = {1: "USD", 2: "CAD"}
    writer = LedgerWriter(db, "questrade")
    warnings = record_opening_positions(
        writer,
        account,
        [_position("ABC", "5", "120", 1), _position("XYZ.TO", "10", None, 2), _position("NOCCY", "1", "1", 3)],
        currencies,
        on=date(2026, 1, 5),
    )
    db.commit()
    assert warnings == ["NOCCY: Questrade didn't say which currency it trades in, so it isn't in the ledger."]

    v = value(db, view="account", today=date(2026, 1, 5))
    held = {r.ticker: r for r in v.rows}
    assert (held["ABC"].account, held["ABC"].registered, held["ABC"].cost, held["ABC"].currency) == (
        "Questrade TFSA 1234",
        True,
        D("600"),
        "USD",
    )
    assert held["XYZ.TO"].cost is None and held["XYZ.TO"].flags == ["missing_cost_basis"]

    # A later sync never rewrites the ledger from a snapshot; it reports the difference.
    later = record_opening_positions(
        LedgerWriter(db, "questrade"),
        account,
        [_position("ABC", "7", "121", 1), _position("XYZ.TO", "10", None, 2)],
        currencies,
        on=date(2026, 2, 5),
    )
    assert later == [
        "ABC in Questrade TFSA 1234: the ledger holds 5, Questrade 7. Add the missing trades with the trade CSV."
    ]
    assert db.query(TradeEvent).count() == 2
    assert [ledger_account_type(t) for t in ("Margin", "Cash", "RRSP", "LIRA", "RESP", "FHSA")] == [
        "non_registered",
        "non_registered",
        "rrsp",
        "lira",
        "resp",
        "fhsa",
    ]


@pytest.mark.parametrize(
    ("symbol", "asset_type", "currency", "expected"),
    [
        ("XEQT", AssetType.ETF, "CAD", "XEQT.TO"),
        ("XEQT.TO", AssetType.ETF, "CAD", "XEQT.TO"),
        ("ABC", AssetType.STOCK, "USD", "ABC"),
        ("SAMP3.SA", AssetType.STOCK, "BRL", "SAMP3.SA"),
        ("BTC", AssetType.CRYPTO, "CAD", "BTC-CAD"),
        ("ETH", AssetType.CRYPTO, "USD", "ETH-USD"),
        ("BTC-USD", AssetType.CRYPTO, "USD", "BTC-USD"),
    ],
)
def test_prices_are_quoted_in_the_assets_currency(db, symbol, asset_type, currency, expected) -> None:
    pytest.importorskip("yfinance")  # installed in CI with backend/requirements.txt
    from backend.services.price_fetcher import PriceFetcher

    asset = Asset(symbol=symbol, name=symbol, asset_type=asset_type, currency=currency)
    assert PriceFetcher(db)._get_yf_symbol(asset) == expected


def test_questrade_opening_rows_in_a_taxable_account_are_called_estimates(db) -> None:
    account = QuestradeAccount(
        number="00005678", type="Margin", status="Active", is_primary=False, is_billing=False, client_account_type=""
    )
    warnings = record_opening_positions(
        LedgerWriter(db, "questrade"), account, [_position("ABC", "5", "120", 1)], {1: "USD"}, on=date(2026, 1, 5)
    )
    assert warnings == [
        "ABC in Questrade Margin 5678: opened in the ledger at Questrade's average entry price on 2026-01-05. "
        "For the tax view this ACB is an estimate (converted at that day's USD rate): import the real trades "
        "with the trade CSV."
    ]
