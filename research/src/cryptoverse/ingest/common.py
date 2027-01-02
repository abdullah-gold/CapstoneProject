"""Shared helpers for post ingestion (coin mentions, HTML cleanup)."""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from html.parser import HTMLParser

DEFAULT_COIN_ALIASES: dict[str, tuple[str, ...]] = {
    "BTC": ("BTC", "Bitcoin"),
    "ETH": ("ETH", "Ethereum", "Ether"),
    "SOL": ("SOL", "Solana"),
    "BNB": ("BNB", "Binance Coin", "Binance Smart Chain"),
    "XRP": ("XRP", "Ripple"),
    "DOGE": ("DOGE", "Dogecoin"),
}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style"}:
            self._skip_depth += 1
        elif tag.lower() in {"br", "p", "div", "li"}:
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"} and self._skip_depth:
            self._skip_depth -= 1
        elif tag.lower() in {"p", "div", "li"}:
            self._parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def text(self) -> str:
        return "".join(self._parts)


def strip_html(value: str) -> str:
    """Convert feed HTML to plain text and normalize whitespace."""
    if not value:
        return ""
    parser = _TextExtractor()
    parser.feed(value)
    parser.close()
    return re.sub(r"\s+", " ", html.unescape(parser.text())).strip()


def _coin_aliases(coin: str) -> tuple[str, ...]:
    aliases = DEFAULT_COIN_ALIASES.get(coin.upper(), (coin.upper(),))
    return tuple(sorted(set(aliases), key=len, reverse=True))


def extract_coins(text: str, coins: Sequence[str]) -> list[str]:
    """Return configured coins mentioned by name or cashtag, in config order."""
    mentioned: list[str] = []
    for coin in coins:
        aliases = "|".join(re.escape(alias) for alias in _coin_aliases(coin))
        pattern = rf"(?<![A-Za-z0-9_])\$?(?:{aliases})(?![A-Za-z0-9_])"
        if re.search(pattern, text, flags=re.IGNORECASE):
            mentioned.append(coin)
    return mentioned
