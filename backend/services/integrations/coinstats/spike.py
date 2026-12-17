"""Print the *shape* of the CoinStats responses this sync reads: field names and types, no values.

Run it once with the real key, before transactions are mapped to ledger events:

    COINSTATS_API_KEY=... python -m backend.services.integrations.coinstats.spike

It reads the portfolio list, one page of coins of the first portfolio that
holds coins, and one page of its transactions (about 17 credits). Amounts,
names, ids and addresses are replaced by their type, so the output is safe
to paste into an issue.
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from typing import Any

from backend.services.integrations.coinstats.client import CoinStatsClient, CoinStatsError

# Values worth seeing because they are vocabulary, not data.
VOCABULARY_KEYS = {"portfolioType", "transactionType", "transferType"}


def shape(value: Any, key: str | None = None) -> Any:
    if isinstance(value, dict):
        return {k: shape(v, k) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    if key in VOCABULARY_KEYS and isinstance(value, str):
        return value
    return type(value).__name__


def main() -> int:
    key = os.environ.get("COINSTATS_API_KEY", "").strip()
    if not key:
        print("Set COINSTATS_API_KEY.", file=sys.stderr)
        return 2
    client = CoinStatsClient(api_key=key)
    try:
        listing = client._get("/v1/portfolio/list", {"includeChildren": "true"})
        leaves = [leaf for p in client.portfolios() for leaf in p.leaves()]
        report: dict[str, Any] = {
            "portfolio_list": shape(listing),
            "portfolio_types": dict(Counter(leaf.type for leaf in leaves)),
        }
        for leaf in leaves:
            coins = client.raw_coins(leaf.portfolio_id)
            if coins:
                report["coins"] = shape({"result": coins})
                tx = client._get(
                    "/v1/portfolio/transactions",
                    {"portfolioId": leaf.portfolio_id, "currency": "USD", "page": 1, "limit": 50},
                )
                rows = tx.get("data", []) if isinstance(tx, dict) else []
                report["transactions"] = shape(
                    {"data": rows[:1], "meta": tx.get("meta") if isinstance(tx, dict) else None}
                )
                report["transaction_types_seen"] = dict(Counter(str(r.get("transactionType")) for r in rows))
                break
    except CoinStatsError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
