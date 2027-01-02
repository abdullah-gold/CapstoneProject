"""Live market data from Binance's public REST API (no API key required).

This source serves real crypto spot prices and order books for the live mode.
It never fabricates values: if the upstream request fails the app returns a
clear 503 instead of falling back to demo numbers. Demo-only modules (forecast,
sentiment, news, overview and assistant) stay unavailable in live mode.
"""

from __future__ import annotations

import json
import math
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .errors import ApiError

# Real assets in the existing frontend catalog that Binance lists against USDT.
# Fictional demo tokens and stock/commodity placeholders are intentionally absent.
LIVE_ASSETS: tuple[tuple[str, str], ...] = (
    ("BTC", "Bitcoin"),
    ("ETH", "Ethereum"),
    ("USDT", "Tether"),
    ("BNB", "BNB"),
    ("XRP", "XRP"),
    ("SOL", "Solana"),
    ("DOGE", "Dogecoin"),
    ("ADA", "Cardano"),
)
SYMBOL_NAMES = dict(LIVE_ASSETS)
SPARK_POINTS = 30


class LiveMarket:
    """Cached Binance spot market data provider."""

    def __init__(
        self,
        base_url: str = "https://api.binance.com",
        *,
        cache_seconds: float = 5.0,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.cache_seconds = float(cache_seconds)
        self.timeout_seconds = float(timeout_seconds)
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    # ---------- transport ----------
    def _get_json(self, path: str, params: dict[str, Any]) -> Any:
        url = f"{self.base_url}{path}?{urlencode(params)}"
        request = Request(url, headers={"User-Agent": "CryptoVerse/1.0", "Accept": "application/json"})
        with urlopen(request, timeout=self.timeout_seconds) as response:  # noqa: S310 - configured base URL
            return json.loads(response.read().decode("utf-8"))

    def _safe_get(self, path: str, params: dict[str, Any]) -> Any:
        try:
            return self._get_json(path, params)
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            raise ApiError(503, "Live market data is temporarily unavailable.") from exc

    # ---------- symbols and quotes ----------
    @staticmethod
    def _pair(symbol: str) -> str:
        return f"{symbol}USDT"

    def _fetch_asset(self, symbol: str) -> dict[str, Any]:
        name = SYMBOL_NAMES[symbol]
        if symbol == "USDT":
            # USDT is the quote/accounting unit: its price in itself is exactly 1.
            return {
                "symbol": "USDT",
                "name": name,
                "priceUsdt": 1.0,
                "change24h": 0.0,
                "spark": [1.0] * SPARK_POINTS,
                "category": "crypto",
            }
        rows = self._safe_get(
            "/api/v3/klines",
            {"symbol": self._pair(symbol), "interval": "1h", "limit": SPARK_POINTS},
        )
        if not isinstance(rows, list) or len(rows) < SPARK_POINTS:
            raise ApiError(503, "Live market data returned an unexpected response.")
        try:
            closes = [float(row[4]) for row in rows[-SPARK_POINTS:]]
        except (TypeError, ValueError, IndexError) as exc:
            raise ApiError(503, "Live market data returned an unexpected response.") from exc
        if not all(math.isfinite(value) and value > 0 for value in closes):
            raise ApiError(503, "Live market data returned an unexpected response.")
        # 24 one-hour intervals before the latest close (30 rows include both endpoints).
        reference = closes[-25]
        change = (closes[-1] / reference - 1.0) * 100.0
        return {
            "symbol": symbol,
            "name": name,
            "priceUsdt": closes[-1],
            "change24h": round(change, 4),
            "spark": closes,
            "category": "crypto",
        }

    def asset(self, symbol: str) -> dict[str, Any] | None:
        symbol = symbol.upper()
        if symbol not in SYMBOL_NAMES:
            return None
        cached = self._cache.get(symbol)
        now = time.monotonic()
        if cached is not None and now - cached[0] < self.cache_seconds:
            return cached[1]
        asset = self._fetch_asset(symbol)
        self._cache[symbol] = (now, asset)
        return asset

    def asset_by_symbol(self, symbol: str) -> dict[str, Any] | None:
        return self.asset(symbol)

    def assets(self) -> list[dict[str, Any]]:
        return [asset for symbol, _ in LIVE_ASSETS if (asset := self.asset(symbol)) is not None]

    def is_crypto(self, symbol: str) -> bool:
        return symbol.upper() in SYMBOL_NAMES

    def crypto_symbols(self) -> list[str]:
        return [symbol for symbol, _ in LIVE_ASSETS]

    def quotes(self, symbols: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for symbol in symbols:
            asset = self.asset(symbol)
            if asset is None:
                raise ApiError(422, f"Unknown asset {symbol}.")
            out.append(
                {
                    "symbol": asset["symbol"],
                    "priceUsdt": asset["priceUsdt"],
                    "change24h": asset["change24h"],
                }
            )
        return out

    # ---------- order book and unsupported demo endpoints ----------
    def order_book(self, symbol: str) -> dict[str, Any] | None:
        symbol = symbol.upper()
        if symbol not in SYMBOL_NAMES or symbol == "USDT":
            return None
        payload = self._safe_get(
            "/api/v3/depth",
            {"symbol": self._pair(symbol), "limit": 8},
        )
        if not isinstance(payload, dict) or "bids" not in payload or "asks" not in payload:
            raise ApiError(503, "Live market data returned an unexpected response.")
        try:
            bids = [{"price": float(price), "amount": float(amount)} for price, amount in payload["bids"][:8]]
            asks = [{"price": float(price), "amount": float(amount)} for price, amount in payload["asks"][:8]]
        except (TypeError, ValueError) as exc:
            raise ApiError(503, "Live market data returned an unexpected response.") from exc
        return {"symbol": symbol, "bids": bids, "asks": asks}

    def overview(self) -> dict[str, Any]:
        raise ApiError(503, "Market overview is not available for the live data source yet.")

    def stories(self) -> list[dict[str, Any]]:
        raise ApiError(503, "News is not available for the live data source yet.")
