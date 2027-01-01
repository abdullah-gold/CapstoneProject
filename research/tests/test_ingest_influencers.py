from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from cryptoverse.config import InfluencerAccountConfig, InfluencerListConfig
from cryptoverse.ingest.influencers import (
    XBudgetExceeded,
    XBudgetGuard,
    XIngestSummary,
    XTweet,
    XUser,
    ingest_influencers,
)
from cryptoverse.ingest.storage import read_raw_posts
from tests.helpers import T0, load_default_config


class FakeXClient:
    def __init__(self, *, posts_per_call: int = 5) -> None:
        self.posts_per_call = posts_per_call
        self.user_calls: list[str] = []
        self.post_calls: list[tuple[str, int]] = []
        self.counter = 0

    def fetch_user(self, handle: str) -> XUser:
        self.user_calls.append(handle)
        return XUser(
            handle=handle,
            user_id=f"id-{handle}",
            account_created_utc=T0 - timedelta(days=500),
            followers=1000,
            following=100,
        )

    def fetch_posts(
        self,
        user: XUser,
        start_utc: datetime,
        end_utc: datetime,
        max_results: int,
    ) -> list[XTweet]:
        self.post_calls.append((user.handle, max_results))
        tweets: list[XTweet] = []
        count = min(max_results, self.posts_per_call)
        for index in range(count):
            self.counter += 1
            tweets.append(
                XTweet(
                    tweet_id=f"{user.handle}-{self.counter}",
                    timestamp_utc=start_utc + timedelta(minutes=index + 1),
                    text=f"Synthetic BTC view {index}",
                    lang="en",
                    likes=1,
                    reposts=0,
                    replies=0,
                )
            )
        return tweets


def _accounts(count: int) -> InfluencerListConfig:
    return InfluencerListConfig(
        inclusion_rule="Synthetic accounts for tests only",
        accounts=[
            InfluencerAccountConfig(
                handle=f"account_{index}",
                reason="Synthetic test fixture",
            )
            for index in range(count)
        ],
    )


def test_budget_guard_stops_x_ingestion_exactly_at_max_reads(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = load_default_config()
    config.sources.influencer.enabled = True
    config.sources.influencer.max_results_per_request = 5
    config.influencer.budget.max_reads_per_day = 10
    config.influencer.budget.max_total_reads = 10
    client = FakeXClient(posts_per_call=5)
    with caplog.at_level("WARNING"):
        summaries = ingest_influencers(
            config,
            _accounts(3),
            start_utc=T0,
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
            client=client,
            collected_at=T0 + timedelta(hours=2),
            run_id="x-budget-test",
        )

    assert len(summaries) == 2
    assert all(isinstance(item, XIngestSummary) for item in summaries)
    assert [item.handle for item in summaries] == ["account_0", "account_1"]
    assert sum(item.fetched for item in summaries) == 10
    assert sum(item.written for item in summaries) == 10
    assert client.user_calls == ["account_0", "account_1"]
    assert client.post_calls == [("account_0", 5), ("account_1", 5)]
    assert "below the minimum request size" in caplog.text
    assert "budget remaining=0" in caplog.text

    usage_path = tmp_path / "data/interim/x_budget_usage.json"
    usage = json.loads(usage_path.read_text(encoding="utf-8"))
    assert usage["reads_today"] == 10
    assert usage["reads_total"] == 10
    assert usage["date"] == "2025-01-01"

    posts = read_raw_posts(tmp_path / "data/raw", source_types=["influencer"])
    assert len(posts) == 10
    assert {post.platform for post in posts} == {"x"}
    assert {post.source_type for post in posts} == {"influencer"}
    assert all(post.followers == 1000 and post.following == 100 for post in posts)
    assert all(post.engagement_collected_at_utc == T0 + timedelta(hours=2) for post in posts)
    assert all(post.account_created_utc == T0 - timedelta(days=500) for post in posts)


def test_budget_guard_handles_partial_page_remaining_and_usage_persistence(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = load_default_config()
    config.sources.influencer.enabled = True
    config.sources.influencer.max_results_per_request = 7
    config.influencer.budget.max_reads_per_day = 12
    config.influencer.budget.max_total_reads = 12
    client = FakeXClient(posts_per_call=5)  # API returns fewer than requested
    with caplog.at_level("WARNING"):
        summaries = ingest_influencers(
            config,
            _accounts(3),
            start_utc=T0,
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
            client=client,
            collected_at=T0 + timedelta(hours=2),
            run_id="x-partial",
        )
    # First account reads 5 (remaining 7), second reads 5 (remaining 2 < minimum 5), stop.
    assert len(summaries) == 2
    assert client.post_calls == [("account_0", 7), ("account_1", 7)]
    usage = json.loads((tmp_path / "data/interim/x_budget_usage.json").read_text(encoding="utf-8"))
    assert usage["reads_total"] == 10
    assert "budget remaining=2 is below" in caplog.text


def test_x_stream_disabled_and_zero_budget_stop_without_network_or_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    config = load_default_config()
    assert config.sources.influencer.enabled is False
    with caplog.at_level("INFO"):
        assert (
            ingest_influencers(
                config,
                _accounts(1),
                start_utc=T0,
                end_utc=T0 + timedelta(hours=1),
                base_dir=tmp_path,
            )
            == []
        )
    assert "stream disabled" in caplog.text

    caplog.clear()
    config.sources.influencer.enabled = True
    assert config.influencer.budget.max_total_reads == 0
    with caplog.at_level("WARNING"):
        assert (
            ingest_influencers(
                config,
                _accounts(1),
                start_utc=T0,
                end_utc=T0 + timedelta(hours=1),
                base_dir=tmp_path,
            )
            == []
        )
    assert "budget exhausted before ingestion started" in caplog.text
    assert not (tmp_path / "data/raw/influencer").exists()


def test_budget_guard_resets_daily_usage_but_keeps_total(tmp_path: Path) -> None:
    usage_path = tmp_path / "x_usage.json"
    guard = XBudgetGuard(
        max_reads_per_day=5,
        max_total_reads=10,
        usage_path=usage_path,
        today=date(2025, 1, 1),
    )
    assert guard.remaining == 5
    guard.consume(5)
    assert guard.remaining == 0
    with pytest.raises(XBudgetExceeded):
        guard.consume(1)
    assert json.loads(usage_path.read_text(encoding="utf-8"))["reads_total"] == 5

    next_day = XBudgetGuard(
        max_reads_per_day=5,
        max_total_reads=10,
        usage_path=usage_path,
        today=date(2025, 1, 2),
    )
    assert next_day.remaining == 5
    next_day.consume(5)
    state = json.loads(usage_path.read_text(encoding="utf-8"))
    assert state["reads_today"] == 5
    assert state["reads_total"] == 10
    assert next_day.remaining == 0

    with pytest.raises(XBudgetExceeded):
        XBudgetGuard(
            max_reads_per_day=5,
            max_total_reads=10,
            usage_path=usage_path,
            today=date(2025, 1, 3),
        ).consume(1)


def test_x_ingest_filters_language_coins_and_window_and_is_idempotent(tmp_path: Path) -> None:
    class MixedClient(FakeXClient):
        def fetch_posts(
            self,
            user: XUser,
            start_utc: datetime,
            end_utc: datetime,
            max_results: int,
        ) -> list[XTweet]:
            return [
                XTweet("valid", T0 + timedelta(minutes=10), "ETH looks strong", "en"),
                XTweet("spanish", T0 + timedelta(minutes=11), "Bitcoin fuerte", "es"),
                XTweet("nocoin", T0 + timedelta(minutes=12), "Good morning", "en"),
                XTweet("outside", T0 - timedelta(hours=2), "Bitcoin old", "en"),
                XTweet("empty", T0 + timedelta(minutes=13), "   ", "en"),
            ]

    config = load_default_config()
    config.sources.influencer.enabled = True
    config.sources.influencer.max_results_per_request = 5
    config.influencer.budget.max_reads_per_day = 10
    config.influencer.budget.max_total_reads = 10
    client = MixedClient()
    kwargs: dict[str, Any] = {
        "start_utc": T0,
        "end_utc": T0 + timedelta(hours=1),
        "base_dir": tmp_path,
        "collected_at": T0 + timedelta(hours=2),
    }
    first = ingest_influencers(config, _accounts(1), client=client, **kwargs)
    assert (first[0].fetched, first[0].written, first[0].skipped) == (5, 1, 0)
    posts = read_raw_posts(tmp_path / "data/raw", source_types=["influencer"])
    assert [post.post_id for post in posts] == ["x:valid:ETH"]
    assert posts[0].coin == "ETH"

    second = ingest_influencers(config, _accounts(1), client=client, **kwargs)
    assert (second[0].written, second[0].skipped) == (0, 1)
    # Reads happened again, so the budget is consumed again, but raw storage is idempotent.
    usage = json.loads((tmp_path / "data/interim/x_budget_usage.json").read_text(encoding="utf-8"))
    assert usage["reads_total"] == 10
    assert len(read_raw_posts(tmp_path / "data/raw", source_types=["influencer"])) == 1
