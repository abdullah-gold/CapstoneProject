"""Market data. DEMO ONLY: deterministic simulated values.

To go live, replace the functions below with a real data source (exchange or data vendor API plus
your price store). Keep the return shapes: the frontend depends on them. Production refuses to
start on demo data unless ALLOW_DEMO_DATA=true (see config.py).
"""

import math
import random
import time

from .util import iso
from datetime import datetime, timezone

# symbol, name, price (USDT), 24h change %, volatility, category, is_new
_ROWS = [
    ("BTC", "Bitcoin", 76056, 0.58, 0.004, "crypto", False),
    ("ETH", "Ethereum", 2245.83, 0.88, 0.004, "crypto", False),
    ("USDT", "Tether", 1, 0.01, 0.0002, "crypto", False),
    ("BNB", "BNB", 694.99, 0.95, 0.004, "crypto", False),
    ("XRP", "XRP", 1.17, -2.66, 0.005, "crypto", False),
    ("SOL", "Solana", 172.05, 4.2, 0.005, "crypto", False),
    ("DOGE", "Dogecoin", 0.1576, -2.1, 0.006, "crypto", False),
    ("ADA", "Cardano", 0.4695, 1.1, 0.005, "crypto", False),
    ("NEWX", "NewX", 0.03377, 12.5, 0.01, "crypto", True),
    ("PEPE2", "Pepe 2.0", 0.000884, -7.3, 0.012, "crypto", True),
    ("NOVA", "Nova", 0.2935, 9.4, 0.01, "crypto", True),
    ("ORBX", "OrbX", 0.1037, -3.2, 0.01, "crypto", True),
    ("NVDAB", "NVIDIA", 184.11, 1.11, 0.002, "stock", False),
    ("AAPLB", "Apple", 213.06, 0.42, 0.0015, "stock", False),
    ("MSFTB", "Microsoft", 411.64, -0.3, 0.0015, "stock", False),
    ("TSLAB", "Tesla", 242, 2.1, 0.003, "stock", False),
    ("AMZNB", "Amazon", 183.31, 0.7, 0.002, "stock", False),
    ("GOLD", "Gold (oz)", 2331.56, 0.35, 0.001, "commodity", False),
    ("SILV", "Silver (oz)", 28.94, 0.8, 0.002, "commodity", False),
    ("OIL", "Crude oil", 71.55, -0.9, 0.003, "commodity", False),
    ("NGAS", "Natural gas", 2.65, 1.6, 0.004, "commodity", False),
    ("COPR", "Copper (lb)", 4.18, 0.2, 0.002, "commodity", False),
]


def _series(price: float, change: float, vol: float, seed: str) -> list[float]:
    rng = random.Random(seed)
    n = 30
    start = price / (1 + change / 100)
    out = []
    for i in range(n):
        t = i / (n - 1)
        base = start + (price - start) * t
        out.append(base * (1 + (rng.random() - 0.5) * vol * 6 * math.sin(t * math.pi)))
    return out


def _build() -> list[dict]:
    items = []
    for symbol, name, price, change, vol, category, is_new in _ROWS:
        item = {
            "symbol": symbol,
            "name": name,
            "priceUsdt": price,
            "change24h": change,
            "spark": _series(price, change, vol, symbol),
            "category": category,
        }
        if is_new:
            item["isNew"] = True
        items.append(item)
    return items


_ASSETS = _build()
_BY_SYMBOL = {a["symbol"]: a for a in _ASSETS}


def assets() -> list[dict]:
    return _ASSETS


def asset_by_symbol(symbol: str) -> dict | None:
    return _BY_SYMBOL.get(symbol)


def is_crypto(symbol: str) -> bool:
    a = _BY_SYMBOL.get(symbol)
    return bool(a and a["category"] == "crypto")


def crypto_symbols() -> list[str]:
    return [a["symbol"] for a in _ASSETS if a["category"] == "crypto"]


def cycle(now: float | None = None) -> dict:
    """The 4-hour forecast and sentiment cycle: last run and next run."""
    step = 4 * 3600
    last = int((time.time() if now is None else now) // step * step)
    f = lambda t: iso(datetime.fromtimestamp(t, timezone.utc))  # noqa: E731
    return {"updatedAt": f(last), "nextRunAt": f(last + step)}


def overview() -> dict:
    return {
        "marketCapUsd": 2.74e12,
        "volume24hUsd": 98.2e9,
        "btcDominancePct": 54.2,
        "change24hPct": 1.2,
        "fearGreed": {"score": 62, "label": "Greed"},
        "cycle": cycle(),
    }


def stories() -> list[dict]:
    return [
        {"id": "s1", "title": "Regulators in several countries publish new guidance on token listings", "source": "Global news", "minutesAgo": 180, "coin": "BTC", "sentiment": "negative"},
        {"id": "s2", "title": "Exchange report: spot volume on SOL climbs while BTC inflows stay flat", "source": "Exchange report", "minutesAgo": 60, "coin": "SOL", "sentiment": "positive"},
        {"id": "s3", "title": "Analysts split on ETH outlook as funding rates cool", "source": "Analyst desk", "minutesAgo": 120, "coin": "ETH", "sentiment": "neutral"},
        {"id": "s4", "title": "New listing NOVA draws heavy early trading volume", "source": "Market watch", "minutesAgo": 30, "coin": "NOVA", "sentiment": "positive"},
    ]


def order_book(symbol: str) -> dict | None:
    a = _BY_SYMBOL.get(symbol)
    if not a or a["category"] != "crypto":
        return None

    def levels(direction: int) -> list[dict]:
        out = []
        for i in range(8):
            x = math.sin((ord(symbol[0]) + 1) * (i + 3) * (7 if direction == 1 else 13)) * 0.5 + 0.5
            notional = 50_000 + x * 400_000
            price = a["priceUsdt"] * (1 + direction * (0.0005 + i * 0.0004))
            out.append({"price": price, "amount": notional / a["priceUsdt"]})
        return out

    return {"symbol": symbol, "asks": levels(1), "bids": levels(-1)}
