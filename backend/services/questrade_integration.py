"""Questrade API integration service.

Questrade uses OAuth 2.0 refresh token flow. Users create a **personal app** in
**API Centre** (account menu on questrade.com), then **Manual authorization** to
generate a token. That token is exchanged at ``login.questrade.com/oauth2/token``
for a short-lived access token and the per-user ``api_server`` base URL.

The legacy ``my.questrade.com/APIAccess`` portal is retired; follow:

https://www.questrade.com/api/documentation/getting-started
"""

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import httpx
from backend.db.models.asset import AssetType
from backend.db.models.trade_ledger import TradeEvent
from backend.services.ledger.loader import compute_ledger
from backend.services.ledger.writer import LedgerConflict, LedgerWriter
from sqlalchemy import select

logger = logging.getLogger(__name__)

TOKEN_URL = "https://login.questrade.com/oauth2/token"


@dataclass
class QuestradeAccount:
    """A Questrade account (TFSA, RRSP, Margin, etc.)."""

    number: str
    type: str
    status: str
    is_primary: bool
    is_billing: bool
    client_account_type: str


@dataclass
class QuestradePosition:
    """A position (holding) in a Questrade account."""

    symbol_id: int
    symbol: str
    open_quantity: Decimal
    current_market_value: Decimal | None
    current_price: Decimal | None
    average_entry_price: Decimal | None
    open_pnl: Decimal | None
    closed_pnl: Decimal | None


@dataclass
class QuestradeBalance:
    """Balance summary for an account."""

    currency: str
    cash: Decimal
    market_value: Decimal
    total_equity: Decimal
    buying_power: Decimal | None
    maintenance_excess: Decimal | None


class QuestradeIntegrationService:
    """Service for integrating with Questrade API.

    Usage:
        1. User generates a manual-auth token in Questrade API Centre (see official getting-started doc)
        2. User pastes that token here as ``refresh_token`` (Questrade's docs refer to the same exchange URL)
        3. Pass refresh_token to constructor; call get_access_token() then API methods
    """

    def __init__(self, refresh_token: str):
        self.refresh_token = refresh_token.strip()
        self._access_token: str | None = None
        self._api_server: str | None = None
        self._expires_at: float | None = None
        self._client: httpx.Client | None = None

    def _ensure_token(self) -> None:
        """Refresh access token if expired or missing."""
        import time

        if self._access_token and self._api_server and self._expires_at and time.time() < self._expires_at - 60:
            return
        self._refresh_token()

    def _refresh_token(self) -> None:
        """Exchange refresh token for access token and api_server URL."""
        import time

        response = httpx.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30.0,
        )
        response.raise_for_status()
        data = response.json()
        self._access_token = data["access_token"]
        self._api_server = data["api_server"].rstrip("/")
        expires_in = int(data.get("expires_in", 1800))
        self._expires_at = time.time() + expires_in
        if "refresh_token" in data:
            self.refresh_token = data["refresh_token"]
            logger.info("Questrade: stored new refresh token for next use")
        if self._client:
            self._client.close()
        self._client = httpx.Client(
            headers={
                "Authorization": f"Bearer {self._access_token}",
                "Content-Type": "application/json",
            },
            timeout=30.0,
        )

    def _get(self, path: str, params: dict | None = None) -> dict:
        """GET from Questrade API (path like 'accounts' or 'accounts/123/positions')."""
        self._ensure_token()
        path = path.strip("/")
        url = f"{self._api_server}/v1/{path}"
        response = self._client.get(url, params=params)
        response.raise_for_status()
        return response.json()

    def get_accounts(self) -> list[QuestradeAccount]:
        """Fetch all accounts for the authenticated user."""
        data = self._get("accounts")
        return [
            QuestradeAccount(
                number=str(acc["number"]),
                type=acc.get("type", ""),
                status=acc.get("status", ""),
                is_primary=acc.get("isPrimary", False),
                is_billing=acc.get("isBilling", False),
                client_account_type=acc.get("clientAccountType", ""),
            )
            for acc in data.get("accounts", [])
        ]

    def get_positions(self, account_number: str) -> list[QuestradePosition]:
        """Fetch positions for an account."""
        data = self._get(f"accounts/{account_number}/positions")
        positions = []
        for p in data.get("positions", []):
            open_qty = Decimal(str(p.get("openQuantity", 0)))
            if open_qty <= 0:
                continue
            positions.append(
                QuestradePosition(
                    symbol_id=p.get("symbolId", 0),
                    symbol=p.get("symbol", ""),
                    open_quantity=open_qty,
                    current_market_value=(
                        Decimal(str(p["currentMarketValue"])) if p.get("currentMarketValue") is not None else None
                    ),
                    current_price=(Decimal(str(p["currentPrice"])) if p.get("currentPrice") is not None else None),
                    average_entry_price=(
                        Decimal(str(p["averageEntryPrice"])) if p.get("averageEntryPrice") is not None else None
                    ),
                    open_pnl=(Decimal(str(p["openPnl"])) if p.get("openPnl") is not None else None),
                    closed_pnl=(Decimal(str(p["closedPnl"])) if p.get("closedPnl") is not None else None),
                )
            )
        return positions

    def get_symbol_currencies(self, symbol_ids: list[int]) -> dict[int, str]:
        """Listing currency per symbol id (``USD`` for US listings, ``CAD`` for Canadian ones)."""
        ids = sorted({i for i in symbol_ids if i})
        found: dict[int, str] = {}
        for start in range(0, len(ids), 100):
            chunk = ids[start : start + 100]
            data = self._get("symbols", params={"ids": ",".join(str(i) for i in chunk)})
            for sym in data.get("symbols", []):
                if sym.get("symbolId") and sym.get("currency"):
                    found[int(sym["symbolId"])] = str(sym["currency"]).upper()
        return found

    def get_balances(self, account_number: str) -> list[QuestradeBalance]:
        """Fetch balances for an account."""
        data = self._get(f"accounts/{account_number}/balances")
        balances = []
        for b in data.get("perCurrencyBalances", []) or []:
            balances.append(
                QuestradeBalance(
                    currency=b.get("currency", "CAD"),
                    cash=Decimal(str(b.get("cash", 0))),
                    market_value=Decimal(str(b.get("marketValue", 0))),
                    total_equity=Decimal(str(b.get("totalEquity", 0))),
                    buying_power=(Decimal(str(b["buyingPower"])) if b.get("buyingPower") is not None else None),
                    maintenance_excess=(
                        Decimal(str(b["maintenanceExcess"])) if b.get("maintenanceExcess") is not None else None
                    ),
                )
            )
        return balances

    def close(self) -> None:
        """Close the HTTP client."""
        if self._client:
            self._client.close()
            self._client = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


# ---------------------------------------------------------------------------
# Trade ledger
# ---------------------------------------------------------------------------

LEDGER_SOURCE = "questrade"

_LEDGER_ACCOUNT_TYPES = {
    "TFSA": "tfsa",
    "FHSA": "fhsa",
    "RRSP": "rrsp",
    "SRRSP": "rrsp",
    "LRRSP": "rrsp",
    "LIRA": "lira",
    "RESP": "resp",
    "FRESP": "resp",
    "RIF": "rrif",
    "RRIF": "rrif",
    "SRIF": "rrif",
    "LRIF": "rrif",
    "PRIF": "rrif",
    "LIF": "rrif",
}


def ledger_account_type(questrade_type: str) -> str:
    """Questrade account type to the ledger's; Cash and Margin accounts are taxable."""
    return _LEDGER_ACCOUNT_TYPES.get((questrade_type or "").strip().upper(), "non_registered")


def record_opening_positions(
    writer: LedgerWriter,
    account: QuestradeAccount,
    positions: list[QuestradePosition],
    currencies: dict[int, str],
    *,
    on: date,
) -> list[str]:
    """Write each position the ledger doesn't hold yet as an opening balance; return warnings.

    The Questrade API gives positions, not trades. A position becomes one
    ``TRANSFER_IN`` at Questrade's average entry price, dated the day of the
    first sync, and only when the ledger has nothing for that account and
    security. After that the ledger is never changed from a snapshot: when the
    quantities differ, the sync says so and the trades go in through the CSV.
    """
    db = writer.db
    warnings: list[str] = []
    ledger_account = writer.account(
        label=f"Questrade {account.type} {account.number[-4:]}",
        broker="questrade",
        account_type=ledger_account_type(account.type),
    )
    held: dict[str, Decimal] | None = None
    for pos in positions:
        symbol = (pos.symbol or "").strip().upper()
        if not symbol:
            continue
        currency = currencies.get(pos.symbol_id)
        if currency is None:
            warnings.append(f"{symbol}: Questrade didn't say which currency it trades in, so it isn't in the ledger.")
            continue
        try:
            security = writer.security(symbol, currency=currency, asset_type=AssetType.STOCK)
        except LedgerConflict as exc:
            warnings.append(f"{symbol}: {exc}")
            continue
        has_events = db.execute(
            select(TradeEvent.id).where(TradeEvent.account_id == ledger_account.id, TradeEvent.asset_id == security.id)
        ).first()
        if has_events is None:
            writer.add(
                source_ref=f"opening:{account.number}:{symbol}",
                account=ledger_account,
                type="TRANSFER_IN",
                on=on,
                asset=security,
                quantity=pos.open_quantity,
                price=pos.average_entry_price,
                currency=currency,
                notes="Opening position from Questrade, at its average entry price.",
            )
            if not ledger_account.is_registered:
                warnings.append(
                    f"{symbol} in {ledger_account.label}: opened in the ledger at Questrade's average entry price "
                    f"on {on.isoformat()}. For the tax view this ACB is an estimate"
                    + (f" (converted at that day's {currency} rate)" if currency != "CAD" else "")
                    + ": import the real trades with the trade CSV."
                )
            continue
        if held is None:
            held = {p.asset: p.quantity for p in compute_ledger(db).positions if p.account.key == ledger_account.label}
        quantity = held.get(symbol, Decimal(0))
        if quantity != pos.open_quantity:
            warnings.append(
                f"{symbol} in {ledger_account.label}: the ledger holds {quantity.normalize():f}, Questrade "
                f"{pos.open_quantity.normalize():f}. Add the missing trades with the trade CSV."
            )
    return warnings
