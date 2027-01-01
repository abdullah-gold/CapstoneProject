from __future__ import annotations

import json
import urllib.parse
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cryptoverse.config import BinanceSourceConfig, load_config
from cryptoverse.ingest.binance import (
    BinanceClient,
    BinanceError,
    HttpResponse,
    ingest_binance,
    interval_to_ms,
)
from cryptoverse.ingest.storage import append_raw_klines, read_raw_kline_records

T0 = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)


def make_kline(open_time: datetime, price: float = 100.0) -> list[object]:
    open_ms = int(open_time.timestamp() * 1000)
    close_ms = open_ms + 3_600_000 - 1
    return [
        open_ms,
        f"{price:.2f}",
        f"{price + 1:.2f}",
        f"{price - 1:.2f}",
        f"{price + 0.5:.2f}",
        "10.0",
        close_ms,
        "1000.0",
        5,
        "5.0",
        "500.0",
        "0",
    ]


def make_config(**overrides: object) -> BinanceSourceConfig:
    data: dict[str, object] = {
        "enabled": True,
        "base_url": "https://binance.test",
        "page_limit": 2,
        "request_timeout_seconds": 5,
        "max_retries": 2,
        "backoff_base_seconds": 1.0,
        "backoff_max_seconds": 10.0,
    }
    data.update(overrides)
    return BinanceSourceConfig.model_validate(data)


def json_response(payload: object, status: int = 200, headers: dict[str, str] | None = None) -> HttpResponse:
    return HttpResponse(status=status, body=json.dumps(payload).encode(), headers=headers or {})


def test_interval_to_ms() -> None:
    assert interval_to_ms("1h") == 3_600_000
    assert interval_to_ms("4h") == 14_400_000
    assert interval_to_ms("15m") == 900_000
    assert interval_to_ms("1d") == 86_400_000
    for bad in ("0h", "1w", "h", ""):
        with pytest.raises(ValueError):
            interval_to_ms(bad)


def test_fetch_klines_paginates_and_filters_window() -> None:
    all_klines = [make_kline(T0 + timedelta(hours=i), 100.0 + i) for i in range(5)]
    calls: list[str] = []

    def transport(url: str, timeout: float) -> HttpResponse:
        calls.append(url)
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        start = int(query["startTime"][0])
        end = int(query["endTime"][0])
        limit = int(query["limit"][0])
        assert query["symbol"] == ["BTCUSDT"]
        assert query["interval"] == ["1h"]
        page = [row for row in all_klines if start <= int(row[0]) <= end][:limit]
        return json_response(page)

    client = BinanceClient(make_config(), transport=transport, sleep=lambda _: None)
    start = T0 + timedelta(hours=1)
    end = T0 + timedelta(hours=4)
    rows = client.fetch_klines("BTCUSDT", "1h", start, end)

    assert [int(row[0]) for row in rows] == [int(make_kline(T0 + timedelta(hours=i))[0]) for i in (1, 2, 3)]
    assert len(calls) == 2
    assert all("limit=2" in url for url in calls)


def test_fetch_klines_retries_429_with_retry_after() -> None:
    kline = make_kline(T0)
    responses = [
        json_response({"msg": "rate limited"}, status=429, headers={"retry-after": "2"}),
        json_response([kline]),
    ]
    sleeps: list[float] = []

    def transport(url: str, timeout: float) -> HttpResponse:
        return responses.pop(0)

    client = BinanceClient(make_config(), transport=transport, sleep=sleeps.append, rand=lambda: 1.0)
    rows = client.fetch_klines("BTCUSDT", "1h", T0, T0 + timedelta(hours=2))

    assert len(rows) == 1
    assert sleeps == [2.0]


def test_fetch_klines_exponential_backoff_increases() -> None:
    kline = make_kline(T0)
    responses = [
        json_response({"msg": "limited"}, status=429),
        json_response({"msg": "limited"}, status=429),
        json_response([kline]),
    ]
    sleeps: list[float] = []

    def transport(url: str, timeout: float) -> HttpResponse:
        return responses.pop(0)

    client = BinanceClient(make_config(), transport=transport, sleep=sleeps.append, rand=lambda: 1.0)
    rows = client.fetch_klines("BTCUSDT", "1h", T0, T0 + timedelta(hours=2))

    assert len(rows) == 1
    assert sleeps == [1.0, 2.0]


def test_fetch_klines_raises_after_max_retries_and_no_retry_on_400() -> None:
    sleeps: list[float] = []

    def always_limited(url: str, timeout: float) -> HttpResponse:
        return json_response({"msg": "limited"}, status=429)

    client = BinanceClient(make_config(max_retries=1), transport=always_limited, sleep=sleeps.append, rand=lambda: 1.0)
    with pytest.raises(BinanceError, match="status 429"):
        client.fetch_klines("BTCUSDT", "1h", T0, T0 + timedelta(hours=2))
    assert len(sleeps) == 1

    calls = 0

    def bad_request(url: str, timeout: float) -> HttpResponse:
        nonlocal calls
        calls += 1
        return json_response({"msg": "bad symbol"}, status=400)

    client = BinanceClient(make_config(), transport=bad_request, sleep=sleeps.append)
    with pytest.raises(BinanceError, match="status 400"):
        client.fetch_klines("BTCUSDT", "1h", T0, T0 + timedelta(hours=2))
    assert calls == 1
    assert len(sleeps) == 1


def test_ingest_idempotent(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    klines = [
        make_kline(datetime(2025, 1, 1, 23, 0, tzinfo=UTC)),
        make_kline(datetime(2025, 1, 2, 0, 0, tzinfo=UTC)),
    ]
    collected_at = datetime(2025, 1, 2, 1, 0, tzinfo=UTC)

    first = append_raw_klines(raw_dir, "BTC", "BTCUSDT", "1h", klines, collected_at)
    assert (first.written, first.skipped) == (2, 0)
    day1 = raw_dir / "binance/BTC/2025-01-01.jsonl"
    day2 = raw_dir / "binance/BTC/2025-01-02.jsonl"
    assert day1.exists() and day2.exists()
    before = day1.read_bytes()

    second = append_raw_klines(raw_dir, "BTC", "BTCUSDT", "1h", klines, collected_at)
    assert (second.written, second.skipped) == (0, 2)
    assert second.files == ()
    assert day1.read_bytes() == before
    assert len(day1.read_text(encoding="utf-8").splitlines()) == 1
    assert len(day2.read_text(encoding="utf-8").splitlines()) == 1

    extra = make_kline(datetime(2025, 1, 1, 22, 0, tzinfo=UTC))
    third = append_raw_klines(raw_dir, "BTC", "BTCUSDT", "1h", [extra, klines[0]], collected_at)
    assert (third.written, third.skipped) == (1, 1)
    assert len(day1.read_text(encoding="utf-8").splitlines()) == 2
    assert day1.read_bytes().startswith(before)

    records = read_raw_kline_records(raw_dir, "BTC")
    assert len(records) == 3
    assert records[0]["source"] == "binance"
    assert records[0]["symbol"] == "BTCUSDT"
    assert records[0]["interval"] == "1h"
    assert extra in [record["kline"] for record in records]


def test_raw_klines_store_malformed_and_naive_time_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least 7 fields"):
        append_raw_klines(tmp_path, "BTC", "BTCUSDT", "1h", [[1, 2]], datetime.now(UTC))
    with pytest.raises(ValueError, match="timezone-aware"):
        append_raw_klines(tmp_path, "BTC", "BTCUSDT", "1h", [make_kline(T0)], datetime(2025, 1, 1))


def test_ingest_binance_uses_storage_and_is_idempotent(tmp_path: Path) -> None:
    config = load_config(Path(__file__).resolve().parents[1] / "config/config.yaml")
    klines = [make_kline(T0 + timedelta(hours=i), 100.0 + i) for i in range(3)]
    calls: list[tuple[str, str, datetime, datetime]] = []

    class FakeClient:
        def fetch_klines(
            self, symbol: str, interval: str, start_utc: datetime, end_utc: datetime
        ) -> list[list[object]]:
            calls.append((symbol, interval, start_utc, end_utc))
            return klines

    collected = datetime(2025, 1, 1, 5, 0, tzinfo=UTC)
    window_end = T0 + timedelta(hours=4)
    first = ingest_binance(
        config, ["BTC"], T0, window_end, tmp_path, client=FakeClient(), collected_at=collected
    )
    assert first[0].coin == "BTC"
    assert first[0].symbol == "BTCUSDT"
    assert first[0].fetched == 3
    assert first[0].written == 3
    assert first[0].skipped == 0
    assert calls[0][0] == "BTCUSDT"
    assert calls[0][1] == "1h"

    second = ingest_binance(
        config, ["BTC"], T0, window_end, tmp_path, client=FakeClient(), collected_at=collected
    )
    assert second[0].written == 0
    assert second[0].skipped == 3
    files = list((tmp_path / "data/raw/binance/BTC").glob("*.jsonl"))
    assert sorted(path.name for path in files) == ["2025-01-01.jsonl"]
