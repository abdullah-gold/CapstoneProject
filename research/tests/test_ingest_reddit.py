from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from cryptoverse.config import RedditSourceConfig
from cryptoverse.ingest.http import HttpResponse
from cryptoverse.ingest.social import (
    RedditClient,
    RedditCredentialsError,
    ingest_reddit,
    reddit_credentials_from_env,
)
from cryptoverse.ingest.storage import read_raw_posts
from tests.helpers import T0, load_default_config


class FakeRedditTransport:
    def __init__(
        self, *, fail_about_times: int = 0, fail_listing_times: int = 0
    ) -> None:
        self.calls: list[tuple[str, str]] = []
        self.about_calls = 0
        self.listing_calls = 0
        self.fail_about_times = fail_about_times
        self.fail_listing_times = fail_listing_times
        self._about_failures = 0
        self._listing_failures = 0

    def __call__(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> HttpResponse:
        self.calls.append((method, url))
        if url == "https://www.reddit.com/api/v1/access_token":
            assert method == "POST"
            assert headers["Authorization"].startswith("Basic ")
            assert body == b"grant_type=client_credentials"
            return HttpResponse(
                200,
                json.dumps({"access_token": "token-123", "expires_in": 3600}).encode(),
                {},
            )
        assert headers["Authorization"] == "Bearer token-123"
        if "/about" in url:
            self.about_calls += 1
            if self._about_failures < self.fail_about_times:
                self._about_failures += 1
                return HttpResponse(429, b"rate limited", {})
            payload = {
                "data": {
                    "created_utc": (T0 - timedelta(days=30)).timestamp(),
                    "link_karma": 40,
                    "comment_karma": 10,
                }
            }
            return HttpResponse(200, json.dumps(payload).encode(), {})
        if "/r/CryptoCurrency/new" in url:
            self.listing_calls += 1
            if self._listing_failures < self.fail_listing_times:
                self._listing_failures += 1
                return HttpResponse(429, b"rate limited", {})
            created = T0.timestamp()
            payload = {
                "data": {
                    "after": None,
                    "children": [
                        {
                            "data": {
                                "id": "abc123",
                                "created_utc": created,
                                "author": "alice",
                                "title": "Bitcoin breaks resistance",
                                "selftext": "Watching $BTC here.",
                                "score": 7,
                                "num_comments": 3,
                                "subreddit": "CryptoCurrency",
                                "permalink": "/r/CryptoCurrency/comments/abc123/bitcoin/",
                            }
                        },
                        {
                            "data": {
                                "id": "automod",
                                "created_utc": created,
                                "author": "AutoModerator",
                                "title": "Daily Bitcoin thread",
                                "selftext": "",
                                "score": 1,
                                "num_comments": 0,
                                "subreddit": "CryptoCurrency",
                            }
                        },
                        {
                            "data": {
                                "id": "other",
                                "created_utc": created,
                                "author": "bob",
                                "title": "No coin mentioned",
                                "selftext": "",
                                "score": 2,
                                "num_comments": 0,
                                "subreddit": "CryptoCurrency",
                            }
                        },
                    ],
                }
            }
            return HttpResponse(200, json.dumps(payload).encode(), {})
        raise AssertionError(f"unexpected request: {method} {url}")


def _reddit_config(**overrides: Any) -> RedditSourceConfig:
    data: dict[str, Any] = {
        "enabled": True,
        "subreddits": ["CryptoCurrency"],
        "max_requests_per_minute": 600000,
        "max_retries": 2,
        "backoff_base_seconds": 1.0,
        "backoff_max_seconds": 10.0,
    }
    data.update(overrides)
    return RedditSourceConfig.model_validate(data)


def test_reddit_oauth_profile_cache_bad_request_and_idempotent_ingest(tmp_path: Path) -> None:
    config = load_default_config()
    config.sources.reddit = _reddit_config()
    transport = FakeRedditTransport(fail_about_times=2)

    sleeps: list[float] = []
    clock = [0.0]

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock[0] += seconds

    client = RedditClient(
        config.sources.reddit,
        "client-id",
        "client-secret",
        "cryptoverse-test/0.1",
        transport=transport,
        sleep=sleep,
        rand=lambda: 1.0,
        monotonic=lambda: clock[0],
    )

    start = T0 - timedelta(hours=1)
    end = T0 + timedelta(hours=1)
    first = ingest_reddit(
        config,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        client=client,
        collected_at=T0 + timedelta(hours=2),
        run_id="reddit-test",
    )
    assert len(first) == 1
    summary = first[0]
    assert summary.error is None
    assert (summary.subreddit, summary.fetched, summary.written, summary.skipped) == (
        "CryptoCurrency",
        1,
        1,
        0,
    )
    # Two simulated 429s are retried with increasing delay before success.
    retry_delays = [value for value in sleeps if value >= 0.5]
    assert retry_delays == [1.0, 2.0]
    assert transport.about_calls == 3
    assert transport.listing_calls == 1

    stored_path = tmp_path / "data/raw/crowd/2025-01-01.jsonl"
    assert stored_path.exists()
    rows = [json.loads(line) for line in stored_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    row = rows[0]
    assert row["post_id"] == "reddit:abc123:BTC"
    assert row["source_type"] == "crowd"
    assert row["platform"] == "reddit"
    assert row["author_id"] == "alice"
    assert row["karma"] == 50
    assert row["followers"] is None
    assert row["subreddit"] == "CryptoCurrency"
    assert row["engagement"] == {"likes": 7, "reposts": 0, "replies": 3}
    assert row["engagement_collected_at_utc"] == "2025-01-01T14:00:00Z"
    assert row["url_or_id"] == "https://www.reddit.com/r/CryptoCurrency/comments/abc123/bitcoin/"

    cache_path = tmp_path / "data/interim/reddit_users.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    assert cache["alice"]["karma"] == 50
    assert cache["alice"]["account_created_utc"] == "2024-12-02T12:00:00Z"

    second = ingest_reddit(
        config,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        client=client,
        collected_at=T0 + timedelta(hours=3),
        run_id="reddit-test-2",
    )
    assert (second[0].written, second[0].skipped) == (0, 1)
    assert transport.about_calls == 3  # cached profile was reused
    assert transport.listing_calls == 2
    assert len(stored_path.read_text(encoding="utf-8").splitlines()) == 1
    assert len(read_raw_posts(tmp_path / "data/raw", source_types=["crowd"])) == 1


def test_rate_limit_backoff(tmp_path: Path) -> None:
    config = load_default_config()
    config.sources.reddit = _reddit_config(max_retries=2)
    transport = FakeRedditTransport(fail_listing_times=2)
    sleeps: list[float] = []
    client = RedditClient(
        config.sources.reddit,
        "client-id",
        "client-secret",
        "cryptoverse-test/0.1",
        transport=transport,
        sleep=sleeps.append,
        rand=lambda: 1.0,
    )
    start = T0 - timedelta(hours=1)
    end = T0 + timedelta(hours=1)
    first = ingest_reddit(
        config,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        client=client,
        collected_at=T0 + timedelta(hours=2),
        run_id="reddit-rate-limit-test",
    )
    assert len(first) == 1
    assert first[0].error is None
    assert (first[0].written, first[0].skipped) == (1, 0)
    # Retries use increasing exponential backoff: base*1, then base*2.
    retry_delays = [value for value in sleeps if value >= 0.5]
    assert retry_delays == [1.0, 2.0]

    second = ingest_reddit(
        config,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        client=client,
        collected_at=T0 + timedelta(hours=3),
        run_id="reddit-rate-limit-test-2",
    )
    assert (second[0].written, second[0].skipped) == (0, 1)
    stored_path = tmp_path / "data/raw/crowd/2025-01-01.jsonl"
    assert len(stored_path.read_text(encoding="utf-8").splitlines()) == 1


def test_reddit_requires_credentials_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET", "REDDIT_USER_AGENT"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RedditCredentialsError, match="REDDIT_CLIENT_ID"):
        reddit_credentials_from_env()

    monkeypatch.setenv("REDDIT_CLIENT_ID", "id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "secret")
    monkeypatch.setenv("REDDIT_USER_AGENT", "agent")
    assert reddit_credentials_from_env() == ("id", "secret", "agent")


def test_reddit_live_ingest_without_client_fails_visibly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_default_config()
    config.sources.reddit = _reddit_config()
    for name in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET", "REDDIT_USER_AGENT"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RedditCredentialsError):
        ingest_reddit(
            config,
            start_utc=T0 - timedelta(hours=1),
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
            run_id="reddit-no-creds",
        )


def test_reddit_disabled_skips_without_client(tmp_path: Path) -> None:
    config = load_default_config()
    config.sources.reddit = _reddit_config(enabled=False)
    assert (
        ingest_reddit(
            config,
            start_utc=T0 - timedelta(hours=1),
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
        )
        == []
    )
