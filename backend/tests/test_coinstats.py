"""CoinStats holdings into the trade ledger. Synthetic payloads shaped like the documented API; no network."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import httpx
import pytest

from backend.api import integrations as integrations_api
from backend.db.models.asset import Asset, AssetType
from backend.db.models.fx_rate import FxRate
from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent
from backend.services.integrations.coinstats.client import CoinStatsClient, CoinStatsError, parse_holding
from backend.services.integrations.coinstats.spike import shape
from backend.services.integrations.coinstats.sync import parse_exclusions, sync_coinstats
from backend.services.ledger.loader import compute_ledger

KEY = "test-key-not-real"

LIST = {
    "result": [
        {
            "portfolioId": "p-parent-0000",
            "portfolioName": "All",
            "portfolioType": "parent",
            "children": [
                {"portfolioId": "p-ex-0001", "portfolioName": "Exchange X", "portfolioType": "exchange"},
                {"portfolioId": "p-wl-0002", "portfolioName": "Wallet Y", "portfolioType": "wallet"},
            ],
        },
        {"portfolioId": "p-mn-0003", "portfolioName": "Old App", "portfolioType": "manual"},
    ]
}


def coin(symbol: str, identifier: str, *, fiat: bool = False, fake: bool = False) -> dict:
    return {"identifier": identifier, "symbol": symbol, "name": symbol.title(), "isFiat": fiat, "isFake": fake}


COINS = {
    "p-ex-0001": [
        {
            "count": 0.5,
            "coin": coin("BTC", "bitcoin"),
            "price": {"USD": 60000, "BTC": 1, "ETH": 20},
            "averageBuy": {"allTime": {"USD": 40000, "BTC": 1, "ETH": 15}},
            "totalCost": {"USD": 20000},
        },
        {"count": 120, "coin": coin("USD", "usd", fiat=True), "price": {"USD": 1}},
        {"count": 5, "coin": coin("SPAM", "spam", fake=True), "price": {"USD": 0}},
    ],
    "p-wl-0002": [
        # The flat averageBuy shape from the guide's example.
        {"count": 2, "coin": coin("ETH", "ethereum"), "price": {"USD": 3000}, "averageBuy": {"USD": 2000}},
        {"count": 10, "coin": coin("TOKZ", "tokz"), "price": {"USD": 1}},
    ],
}


class FakeApi:
    def __init__(self, coins: dict[str, list[dict]] | None = None) -> None:
        self.coins = coins or COINS
        self.requests: list[tuple[str, dict, dict]] = []

    def __call__(self, url: str, params: dict, headers: dict):
        self.requests.append((url, params, headers))
        if url.endswith("/v1/portfolio/list"):
            return LIST
        if url.endswith("/v1/portfolio/coins"):
            return {"result": self.coins.get(params["portfolioId"], [])}
        raise AssertionError(url)


def test_holdings_open_the_ledger_once_per_portfolio(db) -> None:
    db.add(Asset(symbol="ETH", name="ETH", asset_type=AssetType.CRYPTO, currency="CAD", sync_source="trade_ledger"))
    db.add(FxRate(pair="USDCAD", as_of_date=date(2026, 1, 2), rate=D("1.40"), source="bank_of_canada"))
    db.commit()
    api = FakeApi()

    report = sync_coinstats(db, CoinStatsClient(api_key=KEY, http_get=api), on=date(2026, 1, 5), exclude={"old app"})
    db.commit()

    assert (report.portfolios, report.excluded) == (["Exchange X", "Wallet Y"], ["Old App"])
    assert report.accounts_created == ["CoinStats Exchange X", "CoinStats Wallet Y"]
    assert (report.holdings_seen, report.events_added, report.credits_used) == (3, 3, 5 + 8 * 2)
    assert all(headers["X-API-KEY"] == KEY for _, _, headers in api.requests)
    assert api.requests[0][1] == {"includeChildren": "true"}

    events = {
        symbol: (e.type, e.quantity, e.price, e.currency, e.date)
        for e, symbol in db.query(TradeEvent, Asset.symbol).join(Asset, Asset.id == TradeEvent.asset_id)
    }
    assert events == {
        "BTC": ("TRANSFER_IN", D("0.5"), D("40000"), "USD", date(2026, 1, 5)),
        # ETH is already recorded in CAD: 2000 USD x 1.40.
        "ETH": ("TRANSFER_IN", D("2"), D("2800"), "CAD", date(2026, 1, 5)),
        "TOKZ": ("TRANSFER_IN", D("10"), None, "USD", date(2026, 1, 5)),
    }
    assert report.warnings == [
        "ETH in CoinStats Wallet Y: CoinStats' USD average was converted to CAD at the 2026-01-02 Bank of Canada "
        "rate. Import the real trades for an exact ACB.",
        "TOKZ in CoinStats Wallet Y: CoinStats has no average buy price, so its cost is unknown.",
    ]
    assert {a.account_type for a in db.query(InvestmentAccount)} == {"non_registered"}
    held = {p.asset: p.cost for p in compute_ledger(db).positions}
    assert held == {"BTC": D("20000"), "ETH": D("5600"), "TOKZ": None}

    # A later sync reports differences and writes nothing.
    changed = {**COINS, "p-ex-0001": [{**COINS["p-ex-0001"][0], "count": 0.6}]}
    later = sync_coinstats(db, CoinStatsClient(api_key=KEY, http_get=FakeApi(changed)), on=date(2026, 2, 5))
    assert later.events_added == 0
    assert (
        "BTC in CoinStats Exchange X: the ledger holds 0.5, CoinStats 0.6. Add the missing trades with the trade CSV."
        in later.warnings
    )
    assert db.query(TradeEvent).count() == 3


def test_coins_pages_stop_at_the_first_short_page(db) -> None:
    many = [{"count": 1, "coin": coin(f"C{i}", f"c{i}"), "price": {"USD": 1}} for i in range(100)]
    pages = {1: many, 2: many[:3]}

    def api(url: str, params: dict, headers: dict):
        return {"result": pages[params["page"]]}

    client = CoinStatsClient(api_key=KEY, http_get=api)
    assert len(client.holdings("p-1")) == 103 and client.calls == ["/v1/portfolio/coins"] * 2


def test_errors_never_carry_the_key(monkeypatch) -> None:
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(401, json={"message": "Invalid API key"}))
    with pytest.raises(CoinStatsError) as caught:
        CoinStatsClient(api_key=KEY).portfolios()
    assert str(caught.value) == "CoinStats /v1/portfolio/list: HTTP 401" and KEY not in str(caught.value)


def test_parsing_is_tolerant() -> None:
    assert parse_holding({"count": "x", "coin": coin("BTC", "bitcoin")}) is None
    assert parse_holding({"count": 1, "coin": {}}) is None
    held = parse_holding({"count": 1, "coin": coin("btc", "bitcoin"), "averageBuy": {"allTime": {"USD": None}}})
    assert (held.symbol, held.average_buy_usd, held.price_usd) == ("BTC", None, None)
    assert parse_exclusions(" Old App, ,Wallet Y ") == {"old app", "wallet y"}


def test_the_spike_shows_shapes_not_values() -> None:
    assert shape({"result": [{"portfolioId": "p-1", "portfolioType": "exchange", "count": 0.5, "children": []}]}) == {
        "result": [{"children": [], "count": "float", "portfolioId": "str", "portfolioType": "exchange"}]
    }


def test_sync_endpoint(client, db, monkeypatch) -> None:
    settings = integrations_api.get_settings()
    monkeypatch.setattr(settings, "coinstats_api_key", None)
    assert client.get("/v1/integrations/coinstats/status").json()["configured"] is False
    assert client.post("/v1/integrations/coinstats/sync").status_code == 400

    monkeypatch.setattr(settings, "coinstats_api_key", KEY)
    monkeypatch.setattr(settings, "coinstats_exclude_portfolios", "Old App")
    monkeypatch.setattr(
        integrations_api, "CoinStatsClient", lambda api_key: CoinStatsClient(api_key=api_key, http_get=FakeApi())
    )
    response = client.post("/v1/integrations/coinstats/sync")
    assert response.status_code == 200
    body = response.json()
    assert (body["events_added"], body["excluded"]) == (3, ["Old App"])
    assert KEY not in response.text
    assert client.get("/v1/integrations/coinstats/status").json() == {
        "configured": True,
        "excluded_portfolios": ["old app"],
    }


def test_incomplete_responses_are_not_a_successful_empty_sync():
    client = CoinStatsClient(api_key=KEY, http_get=lambda *_: {"message": "error"})
    assert KEY not in repr(client)
    with pytest.raises(CoinStatsError, match="Unexpected"):
        client.portfolios()
    client.http_get = lambda *_: {"result": COINS["p-ex-0001"][:1] * 100}
    with pytest.raises(CoinStatsError, match="pagination"):
        client.holdings("test", max_pages=1)


def test_ambiguous_portfolios_are_rejected_before_writes(db):
    duplicate = {"result": [{"portfolioId": p, "portfolioName": "Default"} for p in ["a", "b"]]}
    with pytest.raises(CoinStatsError, match="duplicate"):
        sync_coinstats(db, CoinStatsClient(api_key=KEY, http_get=lambda *_: duplicate), on=date(2026, 1, 1))
    assert not db.query(InvestmentAccount).count()


def test_coin_cannot_be_valued_as_a_stock_with_the_same_symbol(db):
    db.add(Asset(symbol="BTC", name="Example stock", asset_type=AssetType.STOCK, currency="USD"))
    db.commit()
    report = sync_coinstats(db, CoinStatsClient(api_key=KEY, http_get=FakeApi()), on=date(2026, 1, 1))
    assert any("non-crypto" in warning for warning in report.warnings)
    assert not db.query(TradeEvent).join(Asset).filter(Asset.symbol == "BTC").count()


def test_invalid_children_cannot_turn_an_aggregate_into_a_leaf():
    client = CoinStatsClient("test", http_get=lambda *_: {"result": [{"portfolioId": "p", "children": [None]}]})
    with pytest.raises(CoinStatsError, match="hierarchy"):
        client.portfolios()


def test_invalid_coin_cannot_be_silently_dropped_from_the_portfolio():
    rows = [{"count": 2, "coin": coin("BTC", "bitcoin")}, {"count": 1, "coin": {}}]
    client = CoinStatsClient("test", http_get=lambda *_: {"result": rows})
    with pytest.raises(CoinStatsError, match="partial"):
        client.holdings("p")
