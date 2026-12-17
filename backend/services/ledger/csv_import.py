"""The canonical trade CSV: parse, validate, then preview or commit (``docs/TRADE_LEDGER.md``).

One row per event, whatever the broker. Preview writes nothing to the ledger.
Commit refuses a file with any row error, so the ledger never holds part of a
file. Re-importing rows is a no-op: each row gets a source reference that is
unique per source. That is the broker's ``ref`` when the file has one,
otherwise a hash of the row's values plus how many identical rows came before
it in the file.

Bank of Canada rates the file will need are fetched into the shared
``fx_rates`` cache first (one request per currency) and committed on their
own, so a preview can say which rows have no rate.
"""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from backend.db.models.asset import Asset, AssetType
from backend.db.models.trade_ledger import ACCOUNT_TYPES, EVENT_TYPES, InvestmentAccount, TradeEvent
from backend.services import fx
from backend.services.ledger.loader import FX_LOOKBACK_DAYS, CadRates
from backend.services.ledger.symbols import canonical_symbol, lacks_market_suffix
from backend.services.portfolio_calculator import BALANCE_BASED_ASSET_TYPES
from sqlalchemy import select
from sqlalchemy.orm import Session

SOURCE = "csv"
MANUAL_SOURCE = "manual"
ASSET_SYNC_SOURCE = "trade_ledger"

COLUMNS = (
    "date",
    "account",
    "broker",
    "account_type",
    "type",
    "ticker",
    "quantity",
    "price",
    "amount",
    "currency",
    "fees",
    "fx_rate",
    "transfer_id",
    "settlement_date",
    "ref",
    "asset_type",
    "notes",
)
REQUIRED_COLUMNS = ("date", "account", "type", "currency")
MAX_ROWS = 20_000

SECURITY_TYPES = {
    "stock": AssetType.STOCK,
    "etf": AssetType.ETF,
    "crypto": AssetType.CRYPTO,
    "bond": AssetType.BOND,
    "other": AssetType.OTHER,
}
ACCOUNT_TYPE_ALIASES = {
    "non-registered": "non_registered",
    "nonregistered": "non_registered",
    "taxable": "non_registered",
}

NEEDS_TICKER = {"BUY", "SELL", "DIV", "TRANSFER_IN", "TRANSFER_OUT", "SPLIT"}
NEEDS_QUANTITY = {"BUY", "SELL", "TRANSFER_IN", "TRANSFER_OUT", "SPLIT"}
NEEDS_PRICE = {"BUY", "SELL"}
NEEDS_AMOUNT = {"DIV", "FEE", "DEPOSIT", "WITHDRAW"}
# Rows whose currency must be the security's own currency.
POSITION_ROWS = {"BUY", "SELL", "TRANSFER_IN", "TRANSFER_OUT"}
TRANSFERS = {"TRANSFER_IN", "TRANSFER_OUT"}

# Decimal places and integer digits of each column in ``trade_events``
# (Numeric(28,12), Numeric(20,6), Numeric(18,8)). Values are rounded and checked
# here, so a preview shows what a commit stores and PostgreSQL never overflows.
SCALES = {"quantity": 12, "price": 12, "amount": 6, "fees": 6, "fx_rate": 8}
INTEGER_DIGITS = {"quantity": 16, "price": 16, "amount": 14, "fees": 14, "fx_rate": 10}

# The Bank of Canada's Valet FX series start on the first business day of 2017.
BOC_FX_START = date(2017, 1, 3)
_QUERY_CHUNK = 500


def _num(value: Decimal | None) -> str:
    return "" if value is None else f"{value.normalize():f}"


@dataclass
class TradeRow:
    """A row that parsed and passed its own checks."""

    line: int
    date: date
    type: str
    currency: str
    account: str | None = None
    broker: str | None = None
    account_type: str | None = None
    ticker: str | None = None
    quantity: Decimal | None = None
    price: Decimal | None = None
    amount: Decimal | None = None
    fees: Decimal = Decimal(0)
    fx_rate: Decimal | None = None
    transfer_id: str | None = None
    settlement_date: date | None = None
    ref: str | None = None
    asset_type: str | None = None
    notes: str | None = None

    def fingerprint(self) -> str:
        """Hash of the values that define the event. Notes and account attributes are left out."""
        values = (
            self.date.isoformat(),
            self.settlement_date.isoformat() if self.settlement_date else "",
            self.account or "",
            self.type,
            self.ticker or "",
            _num(self.quantity),
            _num(self.price),
            _num(self.amount),
            self.currency,
            _num(self.fees),
            _num(self.fx_rate),
            self.transfer_id or "",
        )
        return hashlib.sha256("\x1f".join(values).encode()).hexdigest()[:40]


@dataclass
class RowResult:
    line: int
    status: str = "new"  # new | duplicate | error
    row: TradeRow | None = None
    date: date | None = None
    type: str | None = None
    account: str | None = None
    ticker: str | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    source_ref: str | None = None

    def error(self, message: str) -> None:
        self.errors.append(message)
        self.status = "error"


@dataclass
class ImportReport:
    filename: str | None
    rows: list[RowResult] = field(default_factory=list)
    file_errors: list[str] = field(default_factory=list)
    file_warnings: list[str] = field(default_factory=list)
    accounts_to_create: list[str] = field(default_factory=list)
    assets_to_create: list[str] = field(default_factory=list)
    committed: bool = False
    batch_id: str | None = None

    @property
    def has_errors(self) -> bool:
        return bool(self.file_errors) or any(r.status == "error" for r in self.rows)

    def count(self, status: str) -> int:
        return sum(1 for r in self.rows if r.status == status)


# ---------------------------------------------------------------------------
# Parsing one row
# ---------------------------------------------------------------------------


def _text(raw: dict, key: str) -> str | None:
    value = raw.get(key)
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _decimal(raw: dict, key: str, result: RowResult) -> Decimal | None:
    text = _text(raw, key)
    if text is None:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = None
    if value is None or not value.is_finite():
        result.error(f"{key} '{text}' is not a number. Use digits and a dot, like 1234.50.")
        return None
    too_large = value != 0 and value.adjusted() >= INTEGER_DIGITS[key]
    # Checked before rounding (quantize can't hold more digits) and after (9.9999 can round up to 10).
    rounded = None if too_large else value.quantize(Decimal(1).scaleb(-SCALES[key]))
    if rounded is None or (rounded != 0 and rounded.adjusted() >= INTEGER_DIGITS[key]):
        result.error(f"{key} '{text}' is too large.")
        return None
    if rounded != value:
        result.warnings.append(f"{key} rounded to {SCALES[key]} decimal places.")
    return rounded


def _date(raw: dict, key: str, result: RowResult, *, required: bool) -> date | None:
    text = _text(raw, key)
    if text is None:
        if required:
            result.error(f"{key} is missing.")
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        result.error(f"{key} '{text}' is not a date. Use YYYY-MM-DD.")
        return None


def _limited(raw: dict, key: str, limit: int, result: RowResult) -> str | None:
    text = _text(raw, key)
    if text is not None and len(text) > limit:
        result.error(f"{key} is longer than {limit} characters.")
        return None
    return text


def parse_row(raw: dict, line: int) -> RowResult:
    """Check one CSV row on its own. Checks against other rows and the database come later."""
    result = RowResult(line=line)
    type_ = (_text(raw, "type") or "").upper()
    result.type = type_ or None
    result.account = _text(raw, "account")
    result.ticker = (_text(raw, "ticker") or "").upper() or None
    on = _date(raw, "date", result, required=True)
    result.date = on

    if not type_:
        result.error("type is missing.")
    elif type_ not in EVENT_TYPES:
        result.error(f"Unknown type '{type_}'. Use one of: {', '.join(EVENT_TYPES)}.")

    currency = (_text(raw, "currency") or "").upper()
    if not currency:
        result.error("currency is missing.")
    elif len(currency) != 3 or not currency.isascii() or not currency.isalpha():
        result.error(f"currency '{currency}' is not a 3-letter ISO code.")

    account = result.account
    if account is not None and len(account) > 100:
        result.error("account is longer than 100 characters.")
    elif account is None and type_ != "SPLIT":
        result.error("account is missing.")
    if type_ == "SPLIT":
        account = None  # a split applies to the security in every account

    ticker = result.ticker
    if ticker and len(ticker) > 50:
        result.error("ticker is longer than 50 characters.")
    if type_ in NEEDS_TICKER and not ticker:
        result.error(f"{type_} needs a ticker.")
    if ticker and type_ in {"DEPOSIT", "WITHDRAW"}:
        result.warnings.append(f"ticker is ignored on {type_} rows.")
        ticker = None

    quantity = _decimal(raw, "quantity", result)
    price = _decimal(raw, "price", result)
    amount = _decimal(raw, "amount", result)
    fees = _decimal(raw, "fees", result)
    fx_rate = _decimal(raw, "fx_rate", result)

    if type_ in NEEDS_QUANTITY and _text(raw, "quantity") is None:
        result.error(f"{type_} needs a quantity.")
    elif type_ in NEEDS_QUANTITY and quantity is not None and quantity <= 0:
        result.error("quantity must be above zero.")
    if type_ == "SPLIT" and quantity == 1:
        result.error("A split ratio of 1 changes nothing.")
    if type_ in NEEDS_PRICE and _text(raw, "price") is None:
        result.error(f"{type_} needs a price.")
    if price is not None and price < 0:
        result.error("price can't be negative.")
    if type_ in NEEDS_AMOUNT and _text(raw, "amount") is None:
        result.error(f"{type_} needs an amount.")
    elif type_ in NEEDS_AMOUNT and amount is not None and amount <= 0:
        result.error("amount must be above zero.")
    if fees is not None and fees < 0:
        result.error("fees can't be negative.")
    if fx_rate is not None:
        if fx_rate <= 0:
            result.error("fx_rate must be above zero.")
        elif currency == "CAD" and fx_rate != 1:
            result.error("A CAD row can't have an fx_rate other than 1.")

    if type_ in NEEDS_PRICE and amount is not None and quantity is not None and price is not None:
        gross = quantity * price
        expected = gross + (fees or 0) if type_ == "BUY" else gross - (fees or 0)
        if abs(expected - amount) > Decimal("0.01"):
            sign = "+" if type_ == "BUY" else "-"
            result.warnings.append(
                f"amount {_num(amount)} doesn't match quantity x price {sign} fees ({expected:.2f}). "
                "The ledger uses quantity, price and fees."
            )

    transfer_id = _limited(raw, "transfer_id", 64, result)
    if type_ == "TRANSFER_OUT" and not transfer_id:
        result.warnings.append("No transfer_id: these units leave the ledger with their cost.")
    elif type_ == "TRANSFER_IN" and not transfer_id:
        result.warnings.append(
            "No transfer_id: the price is used as the cost per unit."
            if price is not None
            else "No transfer_id and no price: the cost of these units is unknown until you add one."
        )

    settlement = _date(raw, "settlement_date", result, required=False)
    if settlement and on and settlement < on:
        result.error("settlement_date is before date.")

    account_type = _text(raw, "account_type")
    if account_type is not None:
        account_type = ACCOUNT_TYPE_ALIASES.get(account_type.lower(), account_type.lower())
        if account_type not in ACCOUNT_TYPES:
            result.error(f"account_type '{_text(raw, 'account_type')}' isn't one of: {', '.join(ACCOUNT_TYPES)}.")
    broker = _limited(raw, "broker", 50, result)
    asset_type = (_text(raw, "asset_type") or "").lower() or None
    if asset_type is not None and asset_type not in SECURITY_TYPES:
        result.error(f"asset_type '{asset_type}' isn't one of: {', '.join(SECURITY_TYPES)}.")
    ref = _limited(raw, "ref", 128, result)

    if result.status != "error":
        assert on is not None
        result.row = TradeRow(
            line=line,
            date=on,
            type=type_,
            currency=currency,
            account=account,
            broker=broker,
            account_type=account_type,
            ticker=ticker,
            quantity=quantity,
            price=price,
            amount=amount,
            fees=fees if fees is not None else Decimal(0),
            fx_rate=fx_rate,
            transfer_id=transfer_id,
            settlement_date=settlement,
            ref=ref,
            asset_type=asset_type,
            notes=_text(raw, "notes"),
        )
    return result


# ---------------------------------------------------------------------------
# The file against itself and the database
# ---------------------------------------------------------------------------


def _chunks(values: list, size: int = _QUERY_CHUNK):
    for start in range(0, len(values), size):
        yield values[start : start + size]


class TradeCsvImporter:
    """Preview or commit one canonical trade CSV."""

    def __init__(self, db: Session, *, http_get=None, source: str = SOURCE) -> None:
        """``source`` is ``csv`` for files, or ``manual`` for events entered one at a time.

        A manual event always gets a new reference, so entering the same trade
        twice records it twice, as asked.
        """
        if source not in (SOURCE, MANUAL_SOURCE):
            raise ValueError(f"unknown ledger import source {source!r}")
        self.db = db
        self.http_get = http_get
        self.source = source
        self._new_accounts: dict[str, tuple[str, str]] = {}
        self._new_assets: dict[str, tuple[str, str | None]] = {}

    def preview(self, text: str, *, filename: str | None = None) -> ImportReport:
        return self._run(text, filename, commit=False)

    def commit(self, text: str, *, filename: str | None = None) -> ImportReport:
        """Write the file's new rows in one batch, or nothing when any row has an error."""
        return self._run(text, filename, commit=True)

    def _run(self, text: str, filename: str | None, *, commit: bool) -> ImportReport:
        report = ImportReport(filename=filename)
        try:
            raw_rows = self._read(text, report)
        except csv.Error:
            report.file_errors.append("Cannot read this CSV. Check the quoting and field lengths.")
            return report
        report.rows = [parse_row(raw, line) for line, raw in raw_rows]
        if not report.file_errors:
            self._check_accounts(report)
            self._check_assets(report)
            self._assign_refs(report)
            self._mark_duplicates(report)
            self._check_transfers(report)
            self._fetch_rates(report)
            self._check_rates(report)
        if commit and not report.has_errors:
            self._write(report)
        return report

    # -- reading -----------------------------------------------------------------

    def _read(self, text: str, report: ImportReport) -> list[tuple[int, dict]]:
        reader = csv.DictReader(io.StringIO(text), strict=True)
        if not reader.fieldnames:
            report.file_errors.append("The file is empty.")
            return []
        headers = [(h or "").strip().lower() for h in reader.fieldnames]
        repeated = sorted({h for h in headers if h and headers.count(h) > 1})
        if repeated:
            report.file_errors.append(f"Columns appear twice: {', '.join(repeated)}.")
        missing = [c for c in REQUIRED_COLUMNS if c not in headers]
        if missing:
            report.file_errors.append(f"Missing columns: {', '.join(missing)}.")
        ignored = [h for h in headers if h and h not in COLUMNS]
        if ignored:
            report.file_warnings.append(f"Ignored columns: {', '.join(ignored)}.")
        reader.fieldnames = headers
        rows: list[tuple[int, dict]] = []
        for raw in reader:
            if None in raw:
                report.file_errors.append(f"Line {reader.line_num} has more fields than the header.")
                return []
            if not any(isinstance(v, str) and v.strip() for k, v in raw.items() if k is not None):
                continue  # blank line
            rows.append((reader.line_num, raw))
            if len(rows) > MAX_ROWS:
                report.file_errors.append(f"The file has more than {MAX_ROWS} rows. Split it into several files.")
                break
        if not rows and not report.file_errors:
            report.file_errors.append("The file has no rows.")
        return rows

    # -- accounts ----------------------------------------------------------------------

    def _check_accounts(self, report: ImportReport) -> None:
        rows = [r for r in report.rows if r.row and r.row.account]
        labels = sorted({r.row.account for r in rows})
        known: dict[str, tuple[str, str]] = {}
        for chunk in _chunks(labels):
            for account in self.db.execute(
                select(InvestmentAccount).where(InvestmentAccount.label.in_(chunk))
            ).scalars():
                known[account.label] = (account.broker, account.account_type)
        # A new account takes its broker and type from the first row that gives both.
        for r in rows:
            row = r.row
            if row.account not in known and row.broker and row.account_type:
                known[row.account] = (row.broker, row.account_type)
                self._new_accounts[row.account] = known[row.account]
        for r in rows:
            row = r.row
            if row.account not in known:
                r.error(f"Account {row.account} is new: give its broker and account_type on one of its rows.")
                continue
            broker, account_type = known[row.account]
            if row.broker and row.broker.lower() != broker.lower():
                r.error(f"Account {row.account} is at {broker}, but this row says {row.broker}.")
            if row.account_type and row.account_type != account_type:
                r.error(f"Account {row.account} is {account_type}, but this row says {row.account_type}.")
        report.accounts_to_create = sorted(self._new_accounts)

    # -- securities -------------------------------------------------------------------

    def _check_assets(self, report: ImportReport) -> None:
        rows = [r for r in report.rows if r.row and r.row.ticker]
        tickers = sorted({r.row.ticker for r in rows})
        existing: dict[str, Asset] = {}
        for chunk in _chunks(tickers):
            for asset in self.db.execute(select(Asset).where(Asset.symbol.in_(chunk))).scalars():
                existing[asset.symbol] = asset

        currency_of: dict[str, str] = {}
        for symbol, asset in existing.items():
            if not asset.is_liability and asset.asset_type not in BALANCE_BASED_ASSET_TYPES:
                currency_of[symbol] = (asset.currency or "CAD").upper()
        first_currency: dict[str, str] = {}
        asset_type_of: dict[str, str | None] = {}

        for r in rows:
            row = r.row
            symbol = row.ticker
            asset = existing.get(symbol)
            if asset is not None and (asset.is_liability or asset.asset_type in BALANCE_BASED_ASSET_TYPES):
                r.error(f"{symbol} is the symbol of an account in Canopy, not a security.")
                continue
            if row.type in POSITION_ROWS:
                held_in = currency_of.setdefault(symbol, row.currency)
                if held_in != row.currency:
                    r.error(
                        f"{symbol} trades in {held_in}, but this row is in {row.currency}. Record trades in the "
                        "security's own currency, with fx_rate for its CAD value."
                    )
            first_currency.setdefault(symbol, row.currency)
            if asset is None:
                if row.asset_type and not asset_type_of.get(symbol):
                    asset_type_of[symbol] = row.asset_type
                asset_type_of.setdefault(symbol, None)
            elif row.asset_type and SECURITY_TYPES[row.asset_type] != asset.asset_type:
                r.warnings.append(f"{symbol} is already recorded as {asset.asset_type.value}; asset_type is ignored.")

        self._new_assets = {
            symbol: (currency_of.get(symbol, first_currency[symbol]), asset_type_of[symbol]) for symbol in asset_type_of
        }
        warned: set[str] = set()
        for r in rows:
            symbol = r.row.ticker
            if symbol not in self._new_assets or symbol in warned:
                continue
            currency, asset_type = self._new_assets[symbol]
            if lacks_market_suffix(symbol, currency=currency, crypto=asset_type == "crypto"):
                warned.add(symbol)
                r.warnings.append(
                    f"{symbol} is a new CAD security with no market suffix. Wealthsimple and Questrade record "
                    f"Canadian listings as {canonical_symbol(symbol, currency=currency)}; use that, so all your "
                    "accounts share one ACB pool. For crypto, set asset_type to crypto."
                )
        report.assets_to_create = sorted(self._new_assets)

    # -- dedup -----------------------------------------------------------------------------

    def _assign_refs(self, report: ImportReport) -> None:
        seen_refs: dict[str, int] = {}
        occurrences: Counter[str] = Counter()
        for r in report.rows:
            row = r.row
            if row is None:
                continue
            if self.source == MANUAL_SOURCE:
                r.source_ref = f"manual:{uuid.uuid4()}"
            elif row.ref:
                key = hashlib.sha256(f"{row.account or ''}\x1f{row.ref}".encode()).hexdigest()[:40]
                r.source_ref = f"ref:{key}"
                if r.source_ref in seen_refs:
                    r.error(f"ref {row.ref} is repeated in this file (first on line {seen_refs[r.source_ref]}).")
                else:
                    seen_refs[r.source_ref] = r.line
            else:
                fingerprint = row.fingerprint()
                occurrences[fingerprint] += 1
                r.source_ref = f"row:{fingerprint}:{occurrences[fingerprint]}"

    def _mark_duplicates(self, report: ImportReport) -> None:
        refs = [r.source_ref for r in report.rows if r.source_ref]
        stored: set[str] = set()
        for chunk in _chunks(refs):
            stored.update(
                self.db.execute(
                    select(TradeEvent.source_ref).where(
                        TradeEvent.source == self.source, TradeEvent.source_ref.in_(chunk)
                    )
                ).scalars()
            )
        for r in report.rows:
            if r.status == "new" and r.source_ref in stored:
                r.status = "duplicate"

    # -- transfers ------------------------------------------------------------------------

    def _check_transfers(self, report: ImportReport) -> None:
        legs: dict[tuple[str, str], dict[str, list[RowResult]]] = defaultdict(lambda: defaultdict(list))
        file_refs: set[str] = set()
        for r in report.rows:
            row = r.row
            if row and r.status != "error" and row.type in TRANSFERS and row.transfer_id:
                legs[(row.transfer_id, row.ticker)][row.type].append(r)
                file_refs.add(r.source_ref)
        if not legs:
            return
        stored: Counter[tuple[str, str, str]] = Counter()
        transfer_ids = sorted({key[0] for key in legs})
        for chunk in _chunks(transfer_ids):
            rows = self.db.execute(
                select(TradeEvent.transfer_id, Asset.symbol, TradeEvent.type, TradeEvent.source, TradeEvent.source_ref)
                .join(Asset, Asset.id == TradeEvent.asset_id)
                .where(TradeEvent.transfer_id.in_(chunk))
            ).all()
            for transfer_id, symbol, type_, source, source_ref in rows:
                if source == self.source and source_ref in file_refs:
                    continue  # the same row, already imported
                stored[(transfer_id, symbol, type_)] += 1

        for (transfer_id, ticker), by_type in legs.items():
            outs = len(by_type["TRANSFER_OUT"]) + stored[(transfer_id, ticker, "TRANSFER_OUT")]
            ins = len(by_type["TRANSFER_IN"]) + stored[(transfer_id, ticker, "TRANSFER_IN")]
            for type_, rows in by_type.items():
                for r in rows:
                    if r.status == "duplicate":
                        continue
                    if outs > 1 or ins > 1:
                        r.warnings.append(
                            f"Transfer {transfer_id} has {outs} outgoing and {ins} incoming legs for {ticker}. "
                            "Give each move its own transfer_id."
                        )
                    elif type_ == "TRANSFER_IN" and outs == 0:
                        r.warnings.append(
                            f"No TRANSFER_OUT for transfer {transfer_id} and {ticker} yet. Until it is imported, "
                            + (
                                "the price is used as the cost per unit."
                                if r.row.price is not None
                                else "these units have no cost."
                            )
                        )
                    elif type_ == "TRANSFER_OUT" and ins == 0:
                        r.warnings.append(
                            f"No TRANSFER_IN for transfer {transfer_id} and {ticker} yet. Until it is imported, "
                            "these units leave the ledger."
                        )

    # -- FX ------------------------------------------------------------------------------------

    def _needs_rate(self, r: RowResult) -> bool:
        row = r.row
        return row is not None and r.status == "new" and row.currency != "CAD" and row.fx_rate is None

    def _fetch_rates(self, report: ImportReport) -> None:
        """One Bank of Canada request per currency, covering the dates the cache can't answer."""
        cached = CadRates(self.db)
        missing: dict[str, list[date]] = defaultdict(list)
        for r in report.rows:
            row = r.row
            if self._needs_rate(r) and row.date >= BOC_FX_START and cached.rate_on(row.currency, row.date) is None:
                missing[row.currency].append(row.date)
        fetched = False
        for currency, days in sorted(missing.items()):
            try:
                pair = fx.cad_pair(currency)
            except ValueError:
                continue
            fx.backfill_rates(
                self.db,
                start_date=min(days) - timedelta(days=FX_LOOKBACK_DAYS),
                end_date=max(days),
                pair=pair,
                http_get=self.http_get,
            )
            fetched = True
        if fetched:
            self.db.commit()  # the shared rate cache, kept even when this file is only previewed

    def _check_rates(self, report: ImportReport) -> None:
        rates = CadRates(self.db)
        for r in report.rows:
            if self._needs_rate(r) and rates.rate_on(r.row.currency, r.row.date) is None:
                before = " (its rates start in 2017)" if r.row.date < BOC_FX_START else ""
                r.warnings.append(
                    f"No Bank of Canada {r.row.currency} rate for {r.row.date}{before}. Add fx_rate to the row; "
                    "until then its CAD amounts are unknown."
                )

    # -- writing --------------------------------------------------------------------------------

    def _write(self, report: ImportReport) -> None:
        new_rows = [r for r in report.rows if r.status == "new"]
        if not new_rows:
            report.committed = True  # every row was already in the ledger
            return
        accounts: dict[str, InvestmentAccount] = {}
        labels = sorted({r.row.account for r in new_rows if r.row.account})
        for chunk in _chunks(labels):
            for account in self.db.execute(
                select(InvestmentAccount).where(InvestmentAccount.label.in_(chunk))
            ).scalars():
                accounts[account.label] = account
        for label, (broker, account_type) in self._new_accounts.items():
            if label not in accounts:
                accounts[label] = InvestmentAccount(label=label, broker=broker, account_type=account_type)
                self.db.add(accounts[label])

        assets: dict[str, Asset] = {}
        symbols = sorted({r.row.ticker for r in new_rows if r.row.ticker})
        for chunk in _chunks(symbols):
            for asset in self.db.execute(select(Asset).where(Asset.symbol.in_(chunk))).scalars():
                assets[asset.symbol] = asset
        for symbol, (currency, asset_type) in self._new_assets.items():
            if symbol not in assets:
                assets[symbol] = Asset(
                    symbol=symbol,
                    name=symbol,
                    asset_type=SECURITY_TYPES[asset_type or "stock"],
                    currency=currency,
                    country=None,
                    sync_source=ASSET_SYNC_SOURCE,
                )
                self.db.add(assets[symbol])
        self.db.flush()

        batch_id = str(uuid.uuid4())
        for r in new_rows:
            row = r.row
            self.db.add(
                TradeEvent(
                    account_id=accounts[row.account].id if row.account else None,
                    asset_id=assets[row.ticker].id if row.ticker else None,
                    date=row.date,
                    settlement_date=row.settlement_date,
                    type=row.type,
                    quantity=row.quantity,
                    price=row.price,
                    amount=row.amount,
                    currency=row.currency,
                    fees=row.fees,
                    fx_rate_to_cad=row.fx_rate,
                    transfer_id=row.transfer_id,
                    source=self.source,
                    source_ref=r.source_ref,
                    import_batch_id=batch_id,
                    notes=row.notes,
                )
            )
        self.db.flush()
        report.committed = True
        report.batch_id = batch_id
