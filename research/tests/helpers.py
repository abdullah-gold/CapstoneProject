"""Shared, clearly synthetic fixtures for test modules."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from cryptoverse.config import AppConfig, load_config
from cryptoverse.schemas import RawPost

T0 = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "config.yaml"


def load_default_config() -> AppConfig:
    return load_config(CONFIG_PATH)


def make_raw_post(
    post_id: str,
    *,
    timestamp_utc: datetime = T0,
    source_type: str = "crowd",
    platform: str = "reddit",
    coin: str = "BTC",
    text: str | None = None,
    author_id: str = "author-a",
    account_created_utc: datetime | None = None,
    followers: int | None = None,
    following: int | None = None,
    karma: int | None = None,
    subreddit: str | None = None,
    engagement: dict[str, int] | None = None,
    engagement_collected_at_utc: datetime | None = None,
    lang: str = "en",
    url_or_id: str | None = None,
    collected_at_utc: datetime | None = None,
) -> RawPost:
    return RawPost(
        post_id=post_id,
        timestamp_utc=timestamp_utc,
        source_type=source_type,
        platform=platform,
        coin=coin,
        text=text if text is not None else f"Synthetic {post_id} discussion about {coin}",
        author_id=author_id,
        account_created_utc=account_created_utc,
        followers=followers,
        following=following,
        karma=karma,
        subreddit=subreddit,
        engagement=engagement or {"likes": 0, "reposts": 0, "replies": 0},
        engagement_collected_at_utc=engagement_collected_at_utc,
        lang=lang,
        url_or_id=url_or_id if url_or_id is not None else f"https://example.invalid/{post_id}",
        collected_at_utc=collected_at_utc or timestamp_utc,
    )
