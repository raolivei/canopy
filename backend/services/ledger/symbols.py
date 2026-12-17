"""One symbol per security, whichever source records it.

The ACB pool and transfer pairing are keyed by symbol, so the same listing
must get the same symbol from every source. Canadian listings carry their
market suffix (``XEQT.TO``), as in the canonical CSV and the Questrade API;
Wealthsimple statements write them bare (``XEQT``), so a CAD security without
a Canadian suffix is given ``.TO``. Crypto has no market suffix.
"""

from __future__ import annotations

CANADIAN_SUFFIXES = (".TO", ".V", ".NE", ".CN")


def canonical_symbol(symbol: str, *, currency: str, crypto: bool = False) -> str:
    """``XEQT`` in CAD is ``XEQT.TO``; anything else is unchanged (upper-cased)."""
    symbol = symbol.strip().upper()
    if crypto or currency.upper() != "CAD" or symbol.endswith(CANADIAN_SUFFIXES):
        return symbol
    return f"{symbol}.TO"


def lacks_market_suffix(symbol: str, *, currency: str, crypto: bool = False) -> bool:
    """True for a CAD security that other sources would record with ``.TO``."""
    return canonical_symbol(symbol, currency=currency, crypto=crypto) != symbol.strip().upper()
