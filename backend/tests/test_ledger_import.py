"""Canonical trade CSV import, the ledger loader and the ledger API (#155). Synthetic data only."""

from __future__ import annotations

import csv
import io
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from backend.db.models.asset import Asset, AssetType
from backend.db.models.fx_rate import FxRate
from backend.db.models.trade_ledger import InvestmentAccount, TradeEvent
from backend.services import fx as fx_service
from backend.services.ledger.csv_import import COLUMNS, TradeCsvImporter, parse_row
from backend.services.ledger.engine import FlagCode
from backend.services.ledger.loader import compute_ledger

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "trades.csv"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Any Bank of Canada fetch a test doesn't fake fails like an outage would."""

    def offline(url: str) -> dict:
        raise OSError(f"network disabled in tests: {url}")

    monkeypatch.setattr(fx_service, "_default_http_get", offline)


def to_csv(*rows: dict) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c, "") for c in COLUMNS})
    return out.getvalue()


def nr(**row) -> dict:
    """A row in a taxable account at broker-a, with the account attributes on every row."""
    return {"account": "NR-A", "broker": "broker-a", "account_type": "non_registered", "currency": "CAD", **row}


def raw(**values) -> dict:
    return {c: "" for c in COLUMNS} | values


# ---------------------------------------------------------------------------
# One row
# ---------------------------------------------------------------------------


def test_a_valid_buy_parses() -> None:
    result = parse_row(
        raw(date="2025-01-10", account="NR-A", type="buy", ticker="xyz.to", quantity="10", price="50", currency="cad"),
        2,
    )
    assert result.errors == [] and result.status == "new"
    row = result.row
    assert (row.type, row.ticker, row.currency, row.quantity, row.fees) == ("BUY", "XYZ.TO", "CAD", D("10"), D("0"))


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"type": "SWAP"}, "Unknown type 'SWAP'"),
        ({"quantity": ""}, "BUY needs a quantity."),
        ({"price": ""}, "BUY needs a price."),
        ({"quantity": "1,000"}, "quantity '1,000' is not a number"),
        ({"quantity": "NaN"}, "quantity 'NaN' is not a number"),
        ({"quantity": "-1"}, "quantity must be above zero."),
        ({"fees": "-1"}, "fees can't be negative."),
        ({"fx_rate": "1.3"}, "A CAD row can't have an fx_rate other than 1."),
        ({"date": "10/01/2025"}, "date '10/01/2025' is not a date"),
        ({"account": ""}, "account is missing."),
        ({"currency": "C$"}, "currency 'C$' is not a 3-letter ISO code."),
        ({"settlement_date": "2025-01-09"}, "settlement_date is before date."),
        ({"account_type": "margin"}, "account_type 'margin' isn't one of"),
        ({"asset_type": "nft"}, "asset_type 'nft' isn't one of"),
        # Each column's integer digits: fx_rate is Numeric(18,8), amounts Numeric(20,6), units Numeric(28,12).
        ({"fx_rate": "12345678901", "currency": "USD"}, "fx_rate '12345678901' is too large."),
        ({"fees": "123456789012345"}, "fees '123456789012345' is too large."),
        ({"price": "12345678901234567"}, "price '12345678901234567' is too large."),
        ({"fx_rate": "9999999999.999999999", "currency": "USD"}, "fx_rate '9999999999.999999999' is too large."),
    ],
)
def test_row_errors(values: dict, message: str) -> None:
    base = {"date": "2025-01-10", "account": "NR-A", "type": "BUY", "ticker": "XYZ", "quantity": "10"}
    result = parse_row(raw(**(base | {"price": "50", "currency": "CAD"} | values)), 3)
    assert result.status == "error"
    assert any(e.startswith(message) for e in result.errors), result.errors


def test_the_largest_values_each_column_holds_are_accepted() -> None:
    result = parse_row(
        raw(
            date="2025-01-10",
            account="NR-A",
            type="BUY",
            ticker="XYZ",
            quantity="9999999999999999.999999999999",
            price="9999999999999999",
            fees="99999999999999.999999",
            fx_rate="9999999999.99999999",
            currency="USD",
        ),
        2,
    )
    assert result.errors == []


def test_type_specific_rules() -> None:
    split = parse_row(raw(date="2025-07-02", type="SPLIT", ticker="XYZ", quantity="1", currency="CAD"), 2)
    assert "A split ratio of 1 changes nothing." in split.errors
    split_ok = parse_row(
        raw(date="2025-07-02", account="NR-A", type="SPLIT", ticker="XYZ", quantity="2", currency="CAD"), 2
    )
    assert split_ok.row.account is None  # a split has no account
    div = parse_row(raw(date="2025-03-31", account="NR-A", type="DIV", ticker="XYZ", currency="CAD"), 2)
    assert "DIV needs an amount." in div.errors
    deposit = parse_row(
        raw(date="2025-01-06", account="NR-A", type="DEPOSIT", ticker="XYZ", amount="10", currency="CAD"), 2
    )
    assert deposit.row.ticker is None and deposit.warnings == ["ticker is ignored on DEPOSIT rows."]


def test_row_warnings() -> None:
    mismatch = parse_row(
        raw(
            date="2025-01-10",
            account="NR-A",
            type="BUY",
            ticker="XYZ",
            quantity="10",
            price="50",
            fees="5",
            amount="500",
            currency="CAD",
        ),
        2,
    )
    assert mismatch.status == "new"
    assert mismatch.warnings == [
        "amount 500 doesn't match quantity x price + fees (505.00). The ledger uses quantity, price and fees."
    ]
    rounded = parse_row(
        raw(
            date="2025-01-10",
            account="NR-A",
            type="BUY",
            ticker="XYZ",
            quantity="0.1234567890123",
            price="1",
            currency="CAD",
        ),
        2,
    )
    assert rounded.row.quantity == D("0.123456789012") and rounded.warnings == [
        "quantity rounded to 12 decimal places."
    ]
    no_cost = parse_row(
        raw(date="2025-01-10", account="NR-A", type="TRANSFER_IN", ticker="XYZ", quantity="10", currency="CAD"), 2
    )
    assert no_cost.warnings == ["No transfer_id and no price: the cost of these units is unknown until you add one."]
    taxable = parse_row(
        raw(date="2025-01-10", account="NR-A", account_type="Taxable", type="FEE", amount="5", currency="CAD"), 2
    )
    assert taxable.row.account_type == "non_registered"


# ---------------------------------------------------------------------------
# A file against the database
# ---------------------------------------------------------------------------


def test_preview_of_the_example_writes_nothing(db) -> None:
    report = TradeCsvImporter(db).preview(EXAMPLE.read_text(), filename="trades.csv")

    assert report.file_errors == [] and report.file_warnings == []
    assert [r.status for r in report.rows] == ["new"] * 15
    assert all(r.errors == [] and r.warnings == [] for r in report.rows)
    assert report.accounts_to_create == ["BR-1", "CRYPTO-1", "NR-A", "NR-B", "TFSA-1"]
    assert report.assets_to_create == ["ABC", "SAMP3.SA", "TOKEN", "XYZ.TO"]
    assert not report.committed
    assert db.query(TradeEvent).count() == db.query(InvestmentAccount).count() == db.query(Asset).count() == 0


def test_commit_of_the_example_and_the_ledger_it_produces(db) -> None:
    report = TradeCsvImporter(db).commit(EXAMPLE.read_text(), filename="trades.csv")
    db.commit()

    assert report.committed and report.batch_id
    events = db.query(TradeEvent).all()
    assert len(events) == 15
    assert {e.import_batch_id for e in events} == {report.batch_id}
    assert [e.account_id for e in events if e.type == "SPLIT"] == [None]
    securities = {a.symbol: (a.asset_type, a.currency) for a in db.query(Asset)}
    assert securities == {
        "ABC": (AssetType.STOCK, "USD"),
        "SAMP3.SA": (AssetType.STOCK, "BRL"),
        "TOKEN": (AssetType.CRYPTO, "CAD"),
        "XYZ.TO": (AssetType.ETF, "CAD"),
    }
    tfsa = db.query(InvestmentAccount).filter_by(label="TFSA-1").one()
    assert (tfsa.broker, tfsa.account_type, tfsa.is_registered) == ("broker-a", "tfsa", True)

    result = compute_ledger(db)
    assert result.flags == ()
    held = {(p.account.key, p.asset): p for p in result.positions}
    # NR-A: 10 at 50 + 4.95 fees, plus 0.1 reinvested at 50 = 10.1 units costing 509.95; all moved
    # to NR-B, split 2-for-1 to 20.2, half sold: 10.1 left costing 509.95 / 2 = 254.975.
    xyz = held[("NR-B", "XYZ.TO")]
    assert (xyz.quantity, xyz.cost, xyz.first_acquired) == (D("10.1"), D("254.975"), date(2025, 1, 10))
    assert ("NR-A", "XYZ.TO") not in held
    # TFSA: 10 at 51 = 510, split to 20 units.
    assert (held[("TFSA-1", "XYZ.TO")].quantity, held[("TFSA-1", "XYZ.TO")].cost) == (D("20"), D("510"))
    # 5 ABC at 120 USD = 600 USD, at 1.44 = 864.00 CAD.
    abc = held[("NR-A", "ABC")]
    assert (abc.cost, abc.cost_cad) == (D("600"), D("864.0000"))
    # Tax gains for 2025: XYZ.TO 10.1 x 31 - 4.95 = 308.15 against ACB 254.975 is 53.175;
    # SAMP3.SA 50 x 40 - 10 = 1990 BRL x 0.26 = 517.40 against ACB 1599.90 x 50/200 = 399.975 is 117.425.
    assert result.tax_gains_by_year() == {2025: D("170.6")}
    assert [d.amount for d in result.dividends] == [D("5.00")]


def test_importing_again_is_a_no_op(db) -> None:
    importer = TradeCsvImporter(db)
    importer.commit(EXAMPLE.read_text())
    db.commit()

    again = TradeCsvImporter(db).commit(EXAMPLE.read_text())
    db.commit()

    assert [r.status for r in again.rows] == ["duplicate"] * 15
    assert again.committed and again.batch_id is None
    assert db.query(TradeEvent).count() == 15


def test_identical_rows_in_one_file_are_separate_events(db) -> None:
    # Two partial fills at the same price on the same day.
    fill = nr(date="2025-01-10", type="BUY", ticker="XYZ", quantity="5", price="10")
    report = TradeCsvImporter(db).commit(to_csv(fill, fill))
    db.commit()
    assert [r.status for r in report.rows] == ["new", "new"]
    assert db.query(TradeEvent).count() == 2

    again = TradeCsvImporter(db).preview(to_csv(fill, fill, fill))
    assert [r.status for r in again.rows] == ["duplicate", "duplicate", "new"]


def test_notes_do_not_change_identity_but_a_repeated_ref_is_an_error(db) -> None:
    TradeCsvImporter(db).commit(
        to_csv(nr(date="2025-01-10", type="BUY", ticker="XYZ", quantity="5", price="10", notes="first"))
    )
    db.commit()
    renamed = TradeCsvImporter(db).preview(
        to_csv(nr(date="2025-01-10", type="BUY", ticker="XYZ", quantity="5.000", price="10.00", notes="edited"))
    )
    assert renamed.rows[0].status == "duplicate"

    repeated = TradeCsvImporter(db).preview(
        to_csv(
            nr(date="2025-02-10", type="BUY", ticker="XYZ", quantity="1", price="10", ref="R-1"),
            nr(date="2025-02-11", type="BUY", ticker="XYZ", quantity="2", price="10", ref="R-1"),
        )
    )
    assert repeated.rows[1].errors == ["ref R-1 is repeated in this file (first on line 2)."]


def test_a_file_with_any_error_commits_nothing(db) -> None:
    report = TradeCsvImporter(db).commit(
        to_csv(
            nr(date="2025-01-10", type="BUY", ticker="XYZ", quantity="5", price="10"),
            nr(date="2025-01-11", type="BUY", ticker="XYZ", quantity="5"),  # no price
        )
    )
    assert not report.committed and report.has_errors
    assert db.query(TradeEvent).count() == db.query(InvestmentAccount).count() == 0


def test_account_rules(db) -> None:
    db.add(InvestmentAccount(label="NR-A", broker="broker-a", account_type="non_registered"))
    db.commit()
    report = TradeCsvImporter(db).preview(
        to_csv(
            nr(date="2025-01-10", type="FEE", amount="5", account_type="tfsa"),
            nr(date="2025-01-10", type="FEE", amount="5", broker="broker-z"),
            {"date": "2025-01-10", "account": "NEW-1", "type": "FEE", "amount": "5", "currency": "CAD"},
            {"date": "2025-01-11", "account": "NEW-2", "type": "FEE", "amount": "5", "currency": "CAD"},
            {
                "date": "2025-01-12",
                "account": "NEW-2",
                "broker": "b",
                "account_type": "rrsp",
                "type": "FEE",
                "amount": "5",
                "currency": "CAD",
            },
        )
    )
    errors = [r.errors for r in report.rows]
    assert errors[0] == ["Account NR-A is non_registered, but this row says tfsa."]
    assert errors[1] == ["Account NR-A is at broker-a, but this row says broker-z."]
    assert errors[2] == ["Account NEW-1 is new: give its broker and account_type on one of its rows."]
    # A later row can give a new account's attributes.
    assert errors[3] == errors[4] == []
    assert report.accounts_to_create == ["NEW-2"]


def test_security_rules(db) -> None:
    db.add_all(
        [
            Asset(symbol="ABC", name="ABC", asset_type=AssetType.STOCK, currency="USD"),
            Asset(symbol="WS-TFSA", name="Brokerage balance", asset_type=AssetType.RETIREMENT_TFSA, currency="CAD"),
        ]
    )
    db.commit()
    report = TradeCsvImporter(db).preview(
        to_csv(
            nr(date="2025-01-10", type="BUY", ticker="ABC", quantity="1", price="10"),
            nr(date="2025-01-10", type="BUY", ticker="WS-TFSA", quantity="1", price="10"),
            nr(date="2025-01-10", type="BUY", ticker="NEW", quantity="1", price="10", currency="EUR", fx_rate="1.5"),
            nr(date="2025-01-11", type="BUY", ticker="NEW", quantity="1", price="10"),
        )
    )
    assert report.rows[0].errors[0].startswith("ABC trades in USD, but this row is in CAD.")
    assert report.rows[1].errors == ["WS-TFSA is the symbol of an account in Canopy, not a security."]
    assert report.rows[3].errors[0].startswith("NEW trades in EUR, but this row is in CAD.")
    assert report.assets_to_create == ["NEW"]


def test_transfer_legs_are_checked_across_files(db) -> None:
    out_leg = nr(date="2025-06-02", type="TRANSFER_OUT", ticker="XYZ.TO", quantity="10", transfer_id="t-9")
    in_leg = {
        "date": "2025-06-04",
        "account": "NR-B",
        "broker": "broker-b",
        "account_type": "non_registered",
        "type": "TRANSFER_IN",
        "ticker": "XYZ.TO",
        "quantity": "10",
        "currency": "CAD",
        "transfer_id": "t-9",
    }
    first = TradeCsvImporter(db).commit(to_csv(out_leg))
    db.commit()
    assert first.rows[0].warnings == [
        "No TRANSFER_IN for transfer t-9 and XYZ.TO yet. Until it is imported, these units leave the ledger."
    ]

    second = TradeCsvImporter(db).preview(to_csv(in_leg))
    assert second.rows[0].warnings == []

    lone = TradeCsvImporter(db).preview(to_csv(in_leg | {"transfer_id": "t-10"}))
    assert lone.rows[0].warnings == [
        "No TRANSFER_OUT for transfer t-10 and XYZ.TO yet. Until it is imported, these units have no cost."
    ]


def _rows_for_two_files() -> tuple[str, str]:
    rows = list(csv.DictReader(io.StringIO(EXAMPLE.read_text())))
    accounts = {r["account"]: (r["broker"], r["account_type"]) for r in rows if r["broker"]}
    for r in rows:
        if r["account"]:
            r["broker"], r["account_type"] = accounts[r["account"]]
    return to_csv(*rows[::2]), to_csv(*rows[1::2])


def _summary(db) -> tuple:
    result = compute_ledger(db)
    return (
        [(p.account.key, p.asset, p.quantity, p.cost, p.cost_cad, p.first_acquired) for p in result.positions],
        [(p.asset, p.quantity, p.acb_cad) for p in result.pools],
        sorted((r.date, r.account.key, r.asset, r.quantity, r.proceeds, r.cost) for r in result.realized),
        result.tax_gains_by_year(),
        sorted(f.code for f in result.flags),
    )


def test_the_order_files_are_imported_in_does_not_change_the_ledger(db) -> None:
    first, second = _rows_for_two_files()
    TradeCsvImporter(db).commit(first)
    TradeCsvImporter(db).commit(second)
    db.commit()
    forwards = _summary(db)

    for table in (TradeEvent, InvestmentAccount, Asset):
        db.query(table).delete()
    db.commit()
    TradeCsvImporter(db).commit(second)
    TradeCsvImporter(db).commit(first)
    db.commit()

    assert _summary(db) == forwards
    assert forwards[3] == {2025: D("170.6")}


# ---------------------------------------------------------------------------
# Bank of Canada rates
# ---------------------------------------------------------------------------


def test_rates_are_fetched_once_per_currency_and_used_when_the_ledger_is_read(db) -> None:
    urls: list[str] = []

    def boc(url: str) -> dict:
        urls.append(url)
        return {"observations": [{"d": "2025-02-03", "FXBRLCAD": {"v": "0.2400"}}]}

    text = to_csv(
        {
            "date": "2025-02-03",
            "account": "BR-1",
            "broker": "broker-br",
            "account_type": "non_registered",
            "type": "BUY",
            "ticker": "SAMP3.SA",
            "quantity": "100",
            "price": "30",
            "currency": "BRL",
        },
        # A Saturday: the Friday-or-earlier rate within a week applies.
        {
            "date": "2025-02-08",
            "account": "BR-1",
            "type": "BUY",
            "ticker": "SAMP3.SA",
            "quantity": "10",
            "price": "30",
            "currency": "BRL",
        },
        {
            "date": "2016-05-02",
            "account": "BR-1",
            "type": "DIV",
            "ticker": "SAMP3.SA",
            "amount": "10",
            "currency": "BRL",
        },
    )
    report = TradeCsvImporter(db, http_get=boc).commit(text)
    db.commit()

    assert len(urls) == 1 and "/FXBRLCAD/json?start_date=2025-01-27&end_date=2025-02-08" in urls[0]
    assert report.rows[0].warnings == report.rows[1].warnings == []
    assert report.rows[2].warnings == [
        "No Bank of Canada BRL rate for 2016-05-02 (its rates start in 2017). Add fx_rate to the row; "
        "until then its CAD amounts are unknown."
    ]
    position = compute_ledger(db).positions[0]
    # 110 units cost 3300 BRL; at 0.24 that is 792.00 CAD.
    assert (position.cost, position.cost_cad) == (D("3300"), D("792.0000"))


def test_a_rate_cached_later_fills_events_imported_before_it(db) -> None:
    report = TradeCsvImporter(db).commit(
        to_csv(nr(date="2025-02-03", type="BUY", ticker="ABC", quantity="5", price="100", currency="USD"))
    )
    db.commit()
    assert report.rows[0].warnings[0].startswith("No Bank of Canada USD rate for 2025-02-03.")
    before = compute_ledger(db)
    assert before.positions[0].cost_cad is None
    assert [f.code for f in before.flags] == [FlagCode.MISSING_FX_RATE]

    db.add(FxRate(pair="USDCAD", as_of_date=date(2025, 2, 3), rate=D("1.4500"), source="bank_of_canada"))
    db.commit()
    after = compute_ledger(db)
    assert after.positions[0].cost_cad == D("725.0000")  # 500 USD x 1.45
    assert after.flags == ()


# ---------------------------------------------------------------------------
# File problems
# ---------------------------------------------------------------------------


def test_file_level_problems(db) -> None:
    assert TradeCsvImporter(db).preview("").file_errors == ["The file is empty."]
    assert TradeCsvImporter(db).preview("date,account,type,currency\n").file_errors == ["The file has no rows."]
    missing = TradeCsvImporter(db).preview("date,account,type\n2025-01-10,NR-A,FEE\n")
    assert missing.file_errors == ["Missing columns: currency."]
    extra = TradeCsvImporter(db).preview(
        "Date,Account,Broker,Account_Type,Type,Amount,Currency,Memo\n2025-01-10,NR-A,b,tfsa,FEE,5,CAD,x\n"
    )
    assert extra.file_errors == [] and extra.file_warnings == ["Ignored columns: memo."]
    assert extra.rows[0].status == "new"


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


def _upload(text: str, name: str = "trades.csv") -> dict:
    return {"file": (name, text.encode(), "text/csv")}


def test_api_preview_commit_and_lists(client, db) -> None:
    text = EXAMPLE.read_text()
    preview = client.post("/v1/ledger/import/preview", files=_upload(text))
    assert preview.status_code == 200
    body = preview.json()
    assert (body["rows_total"], body["rows_new"], body["committed"]) == (15, 15, False)
    assert db.query(TradeEvent).count() == 0

    commit = client.post("/v1/ledger/import/commit", files=_upload(text))
    assert commit.status_code == 200
    assert commit.json()["committed"] and commit.json()["batch_id"]

    accounts = {a["label"]: a for a in client.get("/v1/ledger/accounts").json()}
    assert set(accounts) == {"BR-1", "CRYPTO-1", "NR-A", "NR-B", "TFSA-1"}
    assert (accounts["NR-A"]["events"], accounts["TFSA-1"]["registered"]) == (7, True)

    nr_b = client.get("/v1/ledger/events", params={"account": "NR-B"}).json()
    assert [(e["type"], e["quantity"]) for e in nr_b] == [("SELL", 10.1), ("TRANSFER_IN", 10.1)]
    brl = client.get("/v1/ledger/events", params={"ticker": "samp3.sa"}).json()
    assert {e["currency"] for e in brl} == {"BRL"} and len(brl) == 3


def test_api_refuses_a_file_with_errors(client, db) -> None:
    text = to_csv(nr(date="2025-01-10", type="BUY", ticker="XYZ", quantity="5"))
    response = client.post("/v1/ledger/import/commit", files=_upload(text))
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert (detail["committed"], detail["rows_error"]) == (False, 1)
    assert detail["rows"][0]["errors"] == ["BUY needs a price."]
    assert db.query(TradeEvent).count() == 0


def test_a_cad_ticker_without_a_market_suffix_is_flagged_once(db) -> None:
    report = TradeCsvImporter(db).preview(
        to_csv(
            nr(date="2025-01-10", type="BUY", ticker="XEQ", quantity="1", price="10"),
            nr(date="2025-01-11", type="BUY", ticker="XEQ", quantity="1", price="10"),
            nr(date="2025-01-11", type="BUY", ticker="COIN", quantity="1", price="10", asset_type="crypto"),
            nr(date="2025-01-11", type="BUY", ticker="XEQ.TO", quantity="1", price="10"),
        )
    )
    assert [r.warnings for r in report.rows] == [
        [
            "XEQ is a new CAD security with no market suffix. Wealthsimple and Questrade record Canadian "
            "listings as XEQ.TO; use that, so all your accounts share one ACB pool. For crypto, set asset_type "
            "to crypto."
        ],
        [],
        [],
        [],
    ]


def test_malformed_trade_files_never_commit_partial_rows(client, db, monkeypatch):
    from backend.api import ledger

    header = "date,type,account,ticker,quantity,price,currency,broker,account_type\n"
    valid = "2025-01-02,BUY,A,XYZ.TO,3,10,CAD,Example,tfsa\n"
    for bad in ['"broken', valid.strip() + ",extra", "x" * 200000]:
        files = _upload(header + valid + bad)
        response = client.post("/v1/ledger/import/commit", files=files)
        assert response.status_code == 422 and response.json()["detail"]["file_errors"]
    assert db.query(TradeEvent).count() == 0
    monkeypatch.setattr(ledger, "MAX_BYTES", 10)
    assert client.post("/v1/ledger/import/preview", files=_upload(header)).status_code == 400
