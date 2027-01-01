"""Binance public REST ingestion for hourly OHLCV klines.

Uses the public /api/v3/klines endpoint (no API key needed), paginates with a
cursor, retries HTTP 429/418/5xx and network errors with exponential backoff
and jitter, and appends unseen raw records through the idempotent storage layer.
"""

from __future__ import annotations

import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..config import AppConfig, BinanceSourceConfig
from ..utils.logging import get_logger, new_run_id
from ..utils.time import utc_now
from .storage import append_raw_klines

_INTERVAL_RE = re.compile(r"^([1-9][0-9]*)([mhd])$")
_INTERVAL_UNIT_MS = {"m": 60_000, "h": 3_600_000, "d": 86_400_000}


class BinanceError(RuntimeError):
    """Raised when Binance returns an unrecoverable error."""


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes
    headers: dict[str, str]


Transport = Callable[[str, float], HttpResponse]


@dataclass(frozen=True)
class IngestSummary:
    coin: str
    symbol: str
    fetched: int
    written: int
    skipped: int


def interval_to_ms(interval: str) -> int:
    """Convert a Binance interval such as 1h or 4h to milliseconds."""
    match = _INTERVAL_RE.match(interval)
    if not match:
        raise ValueError(f"unsupported Binance interval: {interval!r}")
    amount, unit = match.groups()
    return int(amount) * _INTERVAL_UNIT_MS[unit]


def _default_transport(url: str, timeout: float) -> HttpResponse:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": "cryptoverse-research/0.1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            headers = {key.lower(): value for key, value in response.headers.items()}
            return HttpResponse(int(response.status), response.read(), headers)
    except urllib.error.HTTPError as exc:
        headers = {key.lower(): value for key, value in (exc.headers.items() if exc.headers else [])}
        return HttpResponse(int(exc.code), exc.read(), headers)


class BinanceClient:
    """Small REST client with retries, backoff and pagination."""

    def __init__(
        self,
        config: BinanceSourceConfig,
        *,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rand: Callable[[], float] = random.random,
    ) -> None:
        self._config = config
        self._transport = transport or _default_transport
        self._sleep = sleep
        self._rand = rand
        self._logger = get_logger("cryptoverse.ingest.binance")

    def _retry_delay(self, attempt: int, headers: dict[str, str]) -> float:
        retry_after = headers.get("retry-after") or headers.get("Retry-After")
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass
        base = self._config.backoff_base_seconds * (2**attempt)
        jittered = base * (0.5 + 0.5 * self._rand())
        return min(float(self._config.backoff_max_seconds), jittered)

    def _request_json(self, url: str) -> list[list[object]]:
        attempt = 0
        while True:
            error_text = ""
            try:
                response = self._transport(url, float(self._config.request_timeout_seconds))
            except OSError as exc:
                response = HttpResponse(0, b"", {})
                error_text = str(exc)
            else:
                error_text = response.body[:200].decode("utf-8", "replace")

            if 200 <= response.status < 300:
                try:
                    payload = json.loads(response.body)
                except json.JSONDecodeError as exc:
                    raise BinanceError(f"Binance returned invalid JSON: {error_text}") from exc
                if not isinstance(payload, list):
                    raise BinanceError(f"Binance returned unexpected payload: {error_text}")
                return payload

            retryable = response.status == 0 or response.status in {418, 429} or 500 <= response.status < 600
            if not retryable or attempt >= self._config.max_retries:
                raise BinanceError(f"Binance request failed (status {response.status}): {error_text}")

            delay = self._retry_delay(attempt, response.headers)
            self._logger.warning(
                "Binance request failed with status %s; retry %d/%d in %.2fs",
                response.status,
                attempt + 1,
                self._config.max_retries,
                delay,
            )
            self._sleep(delay)
            attempt += 1

    def fetch_klines(
        self,
        symbol: str,
        interval: str,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[list[object]]:
        """Fetch klines with open time in [start_utc, end_utc), sorted and unique."""
        if start_utc.tzinfo is None or end_utc.tzinfo is None:
            raise ValueError("start_utc and end_utc must be timezone-aware UTC")
        start_ms = int(start_utc.astimezone(UTC).timestamp() * 1000)
        end_ms = int(end_utc.astimezone(UTC).timestamp() * 1000)
        if end_ms <= start_ms:
            return []

        step_ms = interval_to_ms(interval)
        limit = int(self._config.page_limit)
        cursor = start_ms
        end_inclusive = end_ms - 1
        collected: dict[int, list[object]] = {}
        endpoint = f"{self._config.base_url.rstrip('/')}/api/v3/klines"

        while cursor < end_ms:
            query = urllib.parse.urlencode(
                {
                    "symbol": symbol,
                    "interval": interval,
                    "startTime": cursor,
                    "endTime": end_inclusive,
                    "limit": limit,
                }
            )
            rows = self._request_json(f"{endpoint}?{query}")
            if not rows:
                break

            last_open: int | None = None
            for row in rows:
                if not isinstance(row, list) or not row:
                    raise BinanceError("Binance kline row is malformed")
                open_time = int(row[0])
                if open_time < start_ms or open_time >= end_ms:
                    continue
                collected.setdefault(open_time, row)
                last_open = open_time if last_open is None else max(last_open, open_time)

            if last_open is None:
                break
            next_cursor = last_open + step_ms
            if next_cursor <= cursor:
                break
            cursor = next_cursor
            if len(rows) < limit:
                break

        return [collected[key] for key in sorted(collected)]


def binance_symbol(coin: str, quote_asset: str) -> str:
    """Build the Binance trading pair for a config coin."""
    return f"{coin}{quote_asset}"


def ingest_binance(
    config: AppConfig,
    coins: Sequence[str],
    start_utc: datetime,
    end_utc: datetime,
    base_dir: Path,
    *,
    client: BinanceClient | None = None,
    collected_at: datetime | None = None,
    run_id: str | None = None,
) -> list[IngestSummary]:
    """Fetch and store raw klines for the requested coins."""
    if not config.sources.binance.enabled:
        raise RuntimeError("Binance source is disabled in config.yaml")
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start and end must be timezone-aware UTC")
    if end_utc <= start_utc:
        raise ValueError("end must be after start")

    rest = client or BinanceClient(config.sources.binance)
    raw_dir = base_dir / config.data.raw_dir
    quote = config.sources.binance.quote_asset
    interval = config.data.frequency
    collected = collected_at or utc_now()
    logger = get_logger("cryptoverse.ingest.binance", run_id=run_id or new_run_id("ingest"))

    summaries: list[IngestSummary] = []
    for coin in coins:
        symbol = binance_symbol(coin, quote)
        klines = rest.fetch_klines(symbol, interval, start_utc, end_utc)
        result = append_raw_klines(raw_dir, coin, symbol, interval, klines, collected)
        summary = IngestSummary(
            coin=coin,
            symbol=symbol,
            fetched=len(klines),
            written=result.written,
            skipped=result.skipped,
        )
        summaries.append(summary)
        logger.info(
            "binance ingest %s (%s): fetched=%d written=%d skipped=%d files=%d",
            coin,
            symbol,
            summary.fetched,
            summary.written,
            summary.skipped,
            len(result.files),
        )
    return summaries
