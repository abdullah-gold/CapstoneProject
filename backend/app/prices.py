"""Public price snapshot helpers used by the WebSocket stream."""

from __future__ import annotations

from collections.abc import Iterable

from . import market
from .errors import ApiError
from .util import now_iso

MAX_SYMBOLS = 50
DEFAULT_SYMBOLS = tuple(market.crypto_symbols())


def parse_symbols(raw: str | Iterable[str] | None) -> list[str]:
    """Validate and de-duplicate requested symbols; defaults to configured crypto assets."""
    if raw is None:
        return list(DEFAULT_SYMBOLS)
    if isinstance(raw, str):
        parts = raw.split(",")
    else:
        parts = [str(part) for part in raw]
    symbols: list[str] = []
    for part in parts:
        symbol = part.strip().upper()
        if not symbol:
            continue
        if not market.asset_by_symbol(symbol):
            raise ApiError(422, f"Unknown asset {symbol}.")
        if symbol not in symbols:
            symbols.append(symbol)
    if not symbols:
        raise ApiError(422, "Subscribe to at least one symbol.")
    if len(symbols) > MAX_SYMBOLS:
        raise ApiError(422, f"Subscribe to at most {MAX_SYMBOLS} symbols at once.")
    return symbols


def snapshot(symbols: list[str], *, demo: bool) -> dict:
    """Return current prices for the selected symbols with an explicit source label."""
    entries = []
    for symbol in parse_symbols(symbols):
        asset = market.asset_by_symbol(symbol)
        entries.append(
            {
                "symbol": symbol,
                "priceUsdt": asset["priceUsdt"],
                "change24h": asset["change24h"],
            }
        )
    return {
        "type": "prices",
        "source": "demo" if demo else "live",
        "demo": demo,
        "updatedAt": now_iso(),
        "prices": entries,
    }
