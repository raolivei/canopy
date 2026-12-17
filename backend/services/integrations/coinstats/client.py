"""Minimal read-only CoinStats API client (https://coinstats.app/api-docs/).

Authenticates with the ``X-API-KEY`` header; the key reads its owner's own
portfolios, so no share token is used. The key is never logged: errors carry
the status code and path only.

Calls and their documented credit cost: ``/v1/portfolio/list`` 5,
``/v1/portfolio/coins`` 8 per page. The free tier has 20,000 credits a month.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

BASE_URL = "https://api.coinstats.app"
TIMEOUT_SECONDS = 20.0
PAGE_LIMIT = 100


class CoinStatsError(RuntimeError):
    """A failed CoinStats call: the status and path, never the key."""


@dataclass(frozen=True)
class CoinStatsPortfolio:
    portfolio_id: str
    name: str
    type: str  # manual, exchange, wallet, platform, parent, other
    children: tuple[CoinStatsPortfolio, ...] = ()

    def leaves(self) -> list[CoinStatsPortfolio]:
        """Portfolios that hold coins themselves (a parent only sums its children)."""
        if not self.children:
            return [self]
        return [leaf for child in self.children for leaf in child.leaves()]


@dataclass(frozen=True)
class CoinStatsHolding:
    identifier: str  # CoinStats coin id, e.g. "bitcoin"
    symbol: str
    name: str
    count: Decimal
    price_usd: Decimal | None
    average_buy_usd: Decimal | None
    total_cost_usd: Decimal | None
    is_fiat: bool = False
    is_fake: bool = False


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _usd(value: Any, *keys: str) -> Decimal | None:
    """``value["allTime"]["USD"]``-style lookup that also accepts the flat ``{"USD": ...}`` shape."""
    if not isinstance(value, dict):
        return None
    for key in keys:
        nested = value.get(key)
        if isinstance(nested, dict) and "USD" in nested:
            return _decimal(nested["USD"])
    return _decimal(value.get("USD"))


def parse_portfolio(item: dict) -> CoinStatsPortfolio:
    children = item.get("children")
    if children is None:
        children = []
    if not isinstance(children, list) or not all(isinstance(child, dict) for child in children):
        raise CoinStatsError("Invalid CoinStats portfolio hierarchy.")
    return CoinStatsPortfolio(
        portfolio_id=str(item.get("portfolioId") or "").strip(),
        name=str(item.get("portfolioName") or "").strip() or "Portfolio",
        type=str(item.get("portfolioType") or "other"),
        children=tuple(parse_portfolio(c) for c in children),
    )


def parse_holding(item: dict) -> CoinStatsHolding | None:
    coin = item.get("coin") if isinstance(item.get("coin"), dict) else {}
    count = _decimal(item.get("count"))
    symbol = str(coin.get("symbol") or "").strip().upper()
    if count is None or not symbol:
        return None
    return CoinStatsHolding(
        identifier=str(coin.get("identifier") or symbol.lower()),
        symbol=symbol,
        name=str(coin.get("name") or symbol),
        count=count,
        price_usd=_usd(item.get("price")),
        average_buy_usd=_usd(item.get("averageBuy"), "allTime"),
        total_cost_usd=_usd(item.get("totalCost")),
        is_fiat=bool(coin.get("isFiat")),
        is_fake=bool(coin.get("isFake")),
    )


@dataclass
class CoinStatsClient:
    api_key: str = field(repr=False)
    base_url: str = BASE_URL
    http_get: Callable[[str, dict, dict], Any] | None = None  # (url, params, headers) -> JSON, for tests
    calls: list[str] = field(default_factory=list)

    def _get(self, path: str, params: dict | None = None) -> Any:
        params = {k: v for k, v in (params or {}).items() if v is not None}
        headers = {"X-API-KEY": self.api_key, "accept": "application/json"}
        url = f"{self.base_url}{path}"
        self.calls.append(path)
        if self.http_get is not None:
            return self.http_get(url, params, headers)
        try:
            response = httpx.get(url, params=params, headers=headers, timeout=TIMEOUT_SECONDS)
        except httpx.HTTPError as exc:
            raise CoinStatsError(f"CoinStats {path}: {type(exc).__name__}") from None
        if response.status_code != 200:
            raise CoinStatsError(f"CoinStats {path}: HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError:
            raise CoinStatsError("Invalid JSON from CoinStats.") from None

    @staticmethod
    def _items(data: Any) -> list[dict]:
        items = data.get("result") if isinstance(data, dict) else None
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise CoinStatsError("Unexpected CoinStats response. No holdings were imported.")
        return items

    def portfolios(self) -> list[CoinStatsPortfolio]:
        data = self._get("/v1/portfolio/list", {"includeChildren": "true"})
        return [parse_portfolio(i) for i in self._items(data)]

    def raw_coins(self, portfolio_id: str, page: int = 1) -> list[dict]:
        data = self._get("/v1/portfolio/coins", {"portfolioId": portfolio_id, "page": page, "limit": PAGE_LIMIT})
        return self._items(data)

    def holdings(self, portfolio_id: str, *, max_pages: int = 20) -> list[CoinStatsHolding]:
        """Every coin in a portfolio. The API returns no total, so pages stop at the first short one."""
        found: list[CoinStatsHolding] = []
        for page in range(1, max_pages + 1):
            items = self.raw_coins(portfolio_id, page)
            for item in items:
                holding = parse_holding(item)
                if holding is None:
                    raise CoinStatsError("Invalid CoinStats holding. Cannot import a partial portfolio.")
                found.append(holding)
            if len(items) < PAGE_LIMIT:
                return found
        raise CoinStatsError("CoinStats pagination limit reached. No partial portfolio was imported.")
