"""Canonical net-worth timeline, daily close backfill and the daily job. Synthetic data only.

Ledger: NR-A buys 10 XYZ.TO on 2025-01-10, XYZ.TO splits 2-for-1 on 2025-03-15, NR-A sells 5 on
2025-04-10, and buys 1 ABC (USD, never priced) on 2025-02-10. Stored closes are in each day's own
units (52 and 54 before the split, 28 and 29 after), as the backfill writes them.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest

from backend.db.models.account_balance_history import AccountBalanceHistory
from backend.db.models.asset import Asset, AssetType
from backend.db.models.fx_rate import FxRate
from backend.db.models.liability import Liability, LiabilityBalanceHistory
from backend.db.models.price_history import PriceHistory
from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent
from backend.jobs import daily
from backend.services.networth import month_ends, timeline
from backend.services.price_backfill import backfill_closes, unadjust_closes

POINTS = [date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 31), date(2025, 4, 30)]


def _close(asset: Asset, on: date, price: str, source: str = "yahoo_close") -> PriceHistory:
    return PriceHistory(
        asset=asset, price=D(price), fetched_at=datetime(on.year, on.month, on.day, tzinfo=UTC), source=source
    )


def seed(db) -> dict:
    xyz = Asset(symbol="XYZ.TO", name="XYZ", asset_type=AssetType.ETF, currency="CAD")
    abc = Asset(symbol="ABC", name="ABC", asset_type=AssetType.STOCK, currency="USD")
    chequing = Asset(symbol="BANK-1", name="Chequing", asset_type=AssetType.BANK_CHECKING, currency="CAD")
    usd = Asset(symbol="BANK-2", name="USD savings", asset_type=AssetType.BANK_SAVINGS, currency="USD")
    brl = Asset(symbol="BANK-3", name="BRL account", asset_type=AssetType.BANK_ACCOUNT, currency="BRL")
    card = Liability(name="Card", institution="Bank X", liability_type="credit_card", currency="CAD")
    account = InvestmentAccount(label="NR-A", broker="broker-a", account_type="non_registered")
    db.add_all([xyz, abc, chequing, usd, brl, card, account])
    db.flush()

    def event(on: date, type_: str, asset: Asset, quantity: str, account_id=account.id, price="10") -> TradeEvent:
        return TradeEvent(
            account_id=account_id,
            asset_id=asset.id,
            date=on,
            type=type_,
            quantity=D(quantity),
            price=D(price) if type_ in ("BUY", "SELL") else None,
            currency=asset.currency,
            source="manual",
        )

    db.add_all(
        [
            event(date(2025, 1, 10), "BUY", xyz, "10"),
            event(date(2025, 2, 10), "BUY", abc, "1"),
            event(date(2025, 3, 15), "SPLIT", xyz, "2", account_id=None),
            event(date(2025, 4, 10), "SELL", xyz, "5"),
            _close(xyz, date(2025, 1, 31), "52"),
            _close(xyz, date(2025, 2, 28), "54"),
            _close(xyz, date(2025, 3, 31), "28"),
            _close(xyz, date(2025, 4, 30), "29"),
            AccountBalanceHistory(
                asset_id=chequing.id, as_of_date=date(2025, 1, 15), balance=D("1000"), currency="CAD"
            ),
            AccountBalanceHistory(
                asset_id=chequing.id, as_of_date=date(2025, 3, 20), balance=D("1200"), currency="CAD"
            ),
            AccountBalanceHistory(asset_id=usd.id, as_of_date=date(2025, 1, 20), balance=D("100"), currency="USD"),
            AccountBalanceHistory(asset_id=brl.id, as_of_date=date(2025, 1, 20), balance=D("50"), currency="BRL"),
            LiabilityBalanceHistory(
                liability_id=card.id, balance=D("300"), recorded_at=datetime(2025, 2, 5, tzinfo=UTC)
            ),
            FxRate(pair="USDCAD", as_of_date=date(2025, 1, 2), rate=D("1.40"), source="bank_of_canada"),
        ]
    )
    db.commit()
    return {"xyz": xyz, "abc": abc}


def test_points_value_holdings_and_carry_balances_forward(db) -> None:
    seed(db)
    points = timeline(db, dates=POINTS, today=date(2025, 5, 1))

    summary = [(p.date, p.holdings, p.cash, p.debt, p.net_worth, p.unpriced, p.stale_accounts) for p in points]
    assert summary == [
        # 10 units before the split: 10 x 52. Cash 1000 + 100 USD x 1.40.
        (date(2025, 1, 31), D("520"), D("1140"), D("0"), D("1660"), [], 0),
        # ABC is held from February but has no price: listed, not valued.
        (date(2025, 2, 28), D("540"), D("1140"), D("300"), D("1380"), ["ABC"], 0),
        # After the split: 20 x 28. The card and both January balances are over 45 days old.
        (date(2025, 3, 31), D("560"), D("1340"), D("300"), D("1600"), ["ABC"], 3),
        # 5 sold: 15 x 29.
        (date(2025, 4, 30), D("435"), D("1340"), D("300"), D("1475"), ["ABC"], 3),
    ]
    # No BRL rate: the balance stays out of the totals and every point says so.
    assert all(p.unconverted == {"BRL": D("50")} and not p.complete for p in points)


def test_an_unlinked_investment_balance_counts_as_investments(db) -> None:
    rrsp = Asset(symbol="RRSP-1", name="RRSP", asset_type=AssetType.RETIREMENT_RRSP, currency="CAD")
    db.add(rrsp)
    db.flush()
    db.add(AccountBalanceHistory(asset_id=rrsp.id, as_of_date=date(2025, 1, 31), balance=D("5000"), currency="CAD"))
    db.commit()
    [point] = timeline(db, dates=[date(2025, 1, 31)])
    assert (point.investments, point.holdings, point.cash, point.complete) == (D("5000"), D("0"), D("0"), True)


def test_month_ends_and_default_dates(db) -> None:
    assert month_ends(date(2024, 11, 15), date(2025, 1, 10)) == [
        date(2024, 11, 30),
        date(2024, 12, 31),
        date(2025, 1, 10),
    ]
    seed(db)
    points = timeline(db, today=date(2025, 3, 5))
    assert [p.date for p in points] == [date(2025, 1, 31), date(2025, 2, 28), date(2025, 3, 5)]


def test_timeline_endpoint(client, db) -> None:
    seed(db)
    body = client.get("/v1/networth/timeline", params={"start": "2025-01-01", "end": "2025-02-28"}).json()
    assert [(p["date"], p["net_worth"], p["complete"]) for p in body["points"]] == [
        ("2025-01-31", 1660.0, False),
        ("2025-02-28", 1380.0, False),
    ]
    assert body["points"][1]["unpriced"] == ["ABC"] and body["stale_after_days"] == 45
    assert client.get("/v1/networth/timeline", params={"start": "2025-03-01", "end": "2025-02-01"}).status_code == 422


def test_closes_are_backfilled_once(db) -> None:
    assets = seed(db)
    asked: list[tuple[str, date]] = []

    def fetch(asset: Asset, start: date):
        asked.append((asset.symbol, start))
        if asset.symbol == "ABC":
            return []
        return [(date(2025, 4, 30), D("29")), (date(2025, 5, 1), D("30")), (date(2025, 5, 2), D("31"))]

    report = backfill_closes(db, fetch)
    db.commit()
    # XYZ.TO has an event before its first stored close. ABC has no closes yet.
    assert sorted(asked) == [("ABC", date(2025, 2, 10)), ("XYZ.TO", date(2025, 1, 10))]
    assert (report.assets, report.closes_added, report.without_prices) == (2, 2, ["ABC"])
    stored = db.query(PriceHistory).filter_by(asset_id=assets["xyz"].id, source="yahoo_close").count()
    assert stored == 6
    assert backfill_closes(db, fetch).closes_added == 0


class FakeFetcher:
    def update_asset_price(self, asset: Asset) -> bool:
        return asset.symbol == "XYZ.TO"

    def fetch_daily_closes(self, asset: Asset, start: date):
        return []


def test_daily_job_steps_run_independently(db) -> None:
    seed(db)

    def boom() -> str:
        raise RuntimeError("down")

    assert daily.run(db, [("prices", lambda: daily.refresh_prices(db, fetcher=FakeFetcher()))]) == 0
    assert daily.refresh_prices(db, fetcher=FakeFetcher()).startswith("1/2 current prices")
    assert daily.run(db, [("one", boom), ("two", lambda: "ok")]) == 1

    urls: list[str] = []

    def boc(url: str) -> dict:
        urls.append(url)
        return {"observations": []}

    assert daily.refresh_rates(db, today=date(2025, 5, 1), http_get=boc) == "1 currencies, 0 rates stored"
    # USD only (the ledger's currencies besides CAD), from a week before the newest cached rate.
    assert len(urls) == 1 and "FXUSDCAD" in urls[0] and "start_date=2025-01-10" in urls[0]
    assert daily.sync_coinstats_step(db, today=date(2025, 5, 1)) == "skipped (no key)"


def test_insight_changes_compare_timeline_points(db) -> None:
    from datetime import timedelta
    from types import SimpleNamespace

    from backend.services.insights_calculator import InsightsCalculator

    today = date.today()
    bank = Asset(symbol="BANK-9", name="Chequing", asset_type=AssetType.BANK_CHECKING, currency="CAD")
    db.add(bank)
    db.flush()
    db.add_all(
        [
            AccountBalanceHistory(
                asset_id=bank.id, as_of_date=today - timedelta(days=40), balance=D("1000"), currency="CAD"
            ),
            AccountBalanceHistory(asset_id=bank.id, as_of_date=today, balance=D("1500"), currency="CAD"),
        ]
    )
    db.commit()
    summary = SimpleNamespace(change_1d=None, change_1m=None, change_ytd=None)
    InsightsCalculator(db)._calculate_changes(summary)
    assert (summary.change_1m, summary.change_1m_percent) == (D("500"), D("50"))
    assert summary.change_1d == D("500")


def test_closes_are_stored_in_each_days_units() -> None:
    days = [date(2025, 3, d) for d in (12, 13, 14, 17, 18)]
    # Yahoo's split-adjusted closes, with a 2-for-1 split on the 14th (its ex-date) and 3-for-1 on the 18th.
    adjusted = [D("9"), D("9.5"), D("9.6"), D("9.7"), D("29")]
    ratios = [D(0), D(0), D("2"), D(0), D("3")]
    assert unadjust_closes(list(zip(days, adjusted, ratios, strict=True))) == [
        (days[0], D("54")),
        (days[1], D("57")),
        (days[2], D("28.8")),
        (days[3], D("29.1")),
        (days[4], D("29")),
    ]
    assert unadjust_closes([]) == []


def test_the_fetcher_unadjusts_yahoo_closes(db, monkeypatch) -> None:
    pytest.importorskip("yfinance")  # installed in CI with backend/requirements.txt
    from backend.services import price_fetcher

    class Day:
        def __init__(self, on: date) -> None:
            self.on = on

        def date(self) -> date:
            return self.on

    class Frame:
        empty = False

        def iterrows(self):
            yield Day(date(2025, 3, 13)), {"Close": 25.0, "Stock Splits": 0.0}
            yield Day(date(2025, 3, 14)), {"Close": float("nan"), "Stock Splits": 0.0}
            yield Day(date(2025, 3, 17)), {"Close": 26.0, "Stock Splits": 2.0}

    class Ticker:
        def __init__(self, symbol: str) -> None:
            self.symbol = symbol

        def history(self, **kwargs):
            assert kwargs["auto_adjust"] is False and kwargs["start"] == "2025-03-13"
            return Frame()

    monkeypatch.setattr(price_fetcher.yf, "Ticker", Ticker)
    asset = Asset(symbol="XYZ.TO", name="XYZ", asset_type=AssetType.ETF, currency="CAD")
    closes = price_fetcher.PriceFetcher(db).fetch_daily_closes(asset, date(2025, 3, 13))
    assert closes == [(date(2025, 3, 13), D("50")), (date(2025, 3, 17), D("26"))]


def test_past_positions_and_the_timeline_agree_across_a_split(db) -> None:
    from backend.services.ledger.positions import value

    seed(db)
    for on, quantity, price, holdings in [
        (date(2025, 2, 28), D("10"), D("54"), D("540")),
        (date(2025, 3, 31), D("20"), D("28"), D("560")),
    ]:
        [row] = [r for r in value(db, as_of=on, today=date(2025, 5, 1)).rows if r.ticker == "XYZ.TO"]
        assert (row.quantity, row.price, row.market_value_cad) == (quantity, price, holdings)
        assert timeline(db, dates=[on])[0].holdings == holdings


def test_missing_post_split_quote_does_not_inflate_wealth(db):
    from backend.services.ledger.positions import value

    seed(db)
    on = date(2025, 3, 16)
    [point] = timeline(db, dates=[on])
    assert point.holdings == 0 and "XYZ.TO" in point.unpriced
    row = next(r for r in value(db, as_of=on).rows if r.ticker == "XYZ.TO")
    assert row.price is None and row.market_value_cad is None


def test_timeline_matches_ledger_for_duplicate_splits_and_same_day_buys(db):
    from backend.services.ledger.positions import value

    xyz = seed(db)["xyz"]
    split = db.query(TradeEvent).filter_by(type="SPLIT").one()
    account = db.query(InvestmentAccount).one()
    db.add_all(
        [
            TradeEvent(
                account_id=account.id,
                asset_id=xyz.id,
                type="BUY",
                date=split.date,
                quantity=D("1"),
                price=D("27"),
                currency="CAD",
                source="manual",
            ),
            TradeEvent(
                asset_id=xyz.id, type="SPLIT", date=split.date, quantity=D("2"), currency="CAD", source="manual"
            ),
        ]
    )
    db.commit()
    on = date(2025, 3, 31)
    assert timeline(db, dates=[on])[0].holdings == value(db, as_of=on).totals["market_value_cad"] == D("588")


def test_backfill_can_extend_history_after_an_older_import(db):
    xyz = seed(db)["xyz"]
    db.query(PriceHistory).filter(
        PriceHistory.asset_id == xyz.id, PriceHistory.fetched_at < datetime(2025, 4, 1)
    ).delete()
    db.commit()

    def fetch(asset, start):
        if asset.symbol != "XYZ.TO":
            return []
        return [(day, D("52")) for day in [date(2025, 1, 10), date(2025, 1, 31), date(2025, 4, 30)] if day >= start]

    assert backfill_closes(db, fetch).closes_added == 2
    db.commit()
    assert backfill_closes(db, fetch).closes_added == 0
    assert timeline(db, dates=[POINTS[0]])[0].holdings == D("520")


def test_new_close_supersedes_stale_cached_price_after_split(db):
    from backend.services.ledger.positions import value

    seed(db)
    xyz = db.query(Asset).filter_by(symbol="XYZ.TO").one()
    xyz.current_price = D("54")
    xyz.price_updated_at = datetime(2025, 2, 28, tzinfo=UTC)
    db.flush()
    on = date(2025, 3, 31)
    row = next(r for r in value(db, as_of=on, today=on).rows if r.ticker == "XYZ.TO")
    assert row.price == D("28")
    assert row.market_value_cad == timeline(db, dates=[on])[0].holdings == D("560")
