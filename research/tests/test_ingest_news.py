from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cryptoverse.config import (
    AppConfig,
    FeedConfig,
    NewsSourceConfig,
    SourceTrustConfig,
)
from cryptoverse.ingest.common import extract_coins, strip_html
from cryptoverse.ingest.http import HttpResponse
from cryptoverse.ingest.news import (
    NewsError,
    RssNewsClient,
    ingest_news,
    parse_feed_to_posts,
)
from cryptoverse.ingest.storage import read_raw_posts

T0 = datetime(2025, 1, 1, 12, 0, tzinfo=UTC)

RSS_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>Example Crypto News</title>
    <language>en-us</language>
    <item>
      <title>Bitcoin rallies as ETH also moves</title>
      <link>https://news.example/bitcoin-rallies</link>
      <guid>article-1</guid>
      <pubDate>Wed, 01 Jan 2025 12:00:00 GMT</pubDate>
      <description><![CDATA[<p>BTC and $ETH traders watch <b>macro</b> data.</p>]]></description>
      <dc:creator>Alice Reporter</dc:creator>
    </item>
    <item>
      <title>Gold stays flat</title>
      <link>https://news.example/gold</link>
      <guid>article-2</guid>
      <pubDate>Wed, 01 Jan 2025 12:05:00 GMT</pubDate>
      <description>No crypto mentioned here.</description>
    </item>
    <item>
      <title>Solana without timestamp</title>
      <link>https://news.example/solana</link>
      <guid>article-3</guid>
      <description>SOL should be skipped because the time is missing.</description>
    </item>
  </channel>
</rss>
"""

ATOM_XML = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Example Atom</title>
  <entry>
    <title>Ethereum upgrade</title>
    <link rel="alternate" href="https://atom.example/eth-upgrade"/>
    <id>tag:atom.example,2025:eth-upgrade</id>
    <published>2025-01-01T13:00:00Z</published>
    <summary>ETH developers ship a testnet change.</summary>
    <author><name>Bob</name></author>
  </entry>
</feed>
"""


def feed_config(**overrides: object) -> FeedConfig:
    data: dict[str, object] = {
        "name": "feed-a",
        "url": "https://feeds.example/rss",
        "tier": "tier_1",
        "enabled": True,
    }
    data.update(overrides)
    return FeedConfig.model_validate(data)


def test_extract_coins_and_strip_html() -> None:
    assert extract_coins("Bitcoin and $ETH beat Solana", ["BTC", "ETH", "SOL"]) == ["BTC", "ETH", "SOL"]
    assert extract_coins("solution ethernet", ["BTC", "ETH", "SOL"]) == []
    assert extract_coins("solution and ether prices", ["BTC", "ETH", "SOL"]) == ["ETH"]
    assert extract_coins("No asset here", ["BTC", "ETH", "SOL"]) == []
    assert strip_html("<p>Hello <b>world</b></p><script>x()</script>") == "Hello world"


def test_parse_rss_feed_creates_one_post_per_mentioned_coin() -> None:
    posts = parse_feed_to_posts(RSS_XML, feed_config(), ["BTC", "ETH", "SOL"], T0 + timedelta(hours=1))
    assert len(posts) == 2
    assert {post.coin for post in posts} == {"BTC", "ETH"}
    for post in posts:
        assert post.source_type == "news"
        assert post.platform == "rss"
        assert post.author_id == "feed-a"
        assert post.lang == "en"
        assert post.timestamp_utc == T0
        assert post.collected_at_utc == T0 + timedelta(hours=1)
        assert post.engagement.likes == post.engagement.reposts == post.engagement.replies == 0
        assert post.engagement_collected_at_utc is None
        assert post.url_or_id == "https://news.example/bitcoin-rallies"
        assert "macro" in post.text
        assert "<" not in post.text
    assert {post.post_id for post in posts} == {
        "rss:feed-a:article-1:BTC",
        "rss:feed-a:article-1:ETH",
    }


def test_parse_atom_feed() -> None:
    posts = parse_feed_to_posts(ATOM_XML, feed_config(name="atom"), ["ETH"], T0)
    assert len(posts) == 1
    post = posts[0]
    assert post.coin == "ETH"
    assert post.author_id == "atom"
    assert post.timestamp_utc == datetime(2025, 1, 1, 13, 0, tzinfo=UTC)
    assert post.url_or_id == "https://atom.example/eth-upgrade"


def test_parse_feed_skips_naive_timestamp_and_rejects_bad_xml() -> None:
    xml = b"""<rss><channel><item><title>Bitcoin</title><guid>x</guid>
    <pubDate>Wed, 01 Jan 2025 12:00:00</pubDate><description>BTC</description></item></channel></rss>"""
    assert parse_feed_to_posts(xml, feed_config(), ["BTC"], T0) == []
    with pytest.raises(NewsError, match="invalid feed XML"):
        parse_feed_to_posts(b"<rss>", feed_config(), ["BTC"], T0)


def test_rss_client_retries_429_with_retry_after_and_backoff() -> None:
    responses = [
        HttpResponse(429, b"slow down", {"retry-after": "2"}),
        HttpResponse(500, b"error", {}),
        HttpResponse(200, RSS_XML, {}),
    ]
    sleeps: list[float] = []

    def transport(url: str, timeout: float) -> HttpResponse:
        assert url == "https://feeds.example/rss"
        return responses.pop(0)

    config = NewsSourceConfig(
        enabled=True,
        request_timeout_seconds=5,
        max_retries=2,
        backoff_base_seconds=1.0,
        backoff_max_seconds=10.0,
    )
    client = RssNewsClient(config, transport=transport, sleep=sleeps.append, rand=lambda: 1.0)
    assert client.fetch("https://feeds.example/rss") == RSS_XML
    assert sleeps == [2.0, 2.0]


def test_rss_client_stops_after_max_retries_and_no_retry_on_404() -> None:
    sleeps: list[float] = []

    def limited(url: str, timeout: float) -> HttpResponse:
        return HttpResponse(429, b"limited", {})

    config = NewsSourceConfig(
        enabled=True,
        request_timeout_seconds=5,
        max_retries=1,
        backoff_base_seconds=1.0,
        backoff_max_seconds=10.0,
    )
    client = RssNewsClient(config, transport=limited, sleep=sleeps.append, rand=lambda: 1.0)
    with pytest.raises(NewsError):
        client.fetch("https://feeds.example/rss")
    assert sleeps == [1.0]

    calls = 0

    def not_found(url: str, timeout: float) -> HttpResponse:
        nonlocal calls
        calls += 1
        return HttpResponse(404, b"not found", {})

    client = RssNewsClient(config, transport=not_found, sleep=sleeps.append)
    with pytest.raises(NewsError, match="status 404"):
        client.fetch("https://feeds.example/rss")
    assert calls == 1


class _FakeNewsClient:
    def __init__(self) -> None:
        self.calls = 0

    def fetch(self, url: str) -> bytes:
        self.calls += 1
        return RSS_XML


def test_ingest_news_filters_window_and_is_idempotent(tmp_path: Path) -> None:
    config = AppConfig.model_validate(
        {
            **__import__("yaml").safe_load(
                (Path(__file__).resolve().parents[1] / "config/config.yaml").read_text(encoding="utf-8")
            ),
        }
    )
    trust = SourceTrustConfig.model_validate(
        {
            "news_tiers": {"tier_1": 1.0, "tier_2": 0.7},
            "feeds": [feed_config().model_dump()],
            "crowd": {"default": 0.5, "subreddits": {}},
            "influencer": {"default": 0.8},
        }
    )
    client = _FakeNewsClient()
    start = T0 - timedelta(hours=1)
    end = T0 + timedelta(hours=1)
    first = ingest_news(
        config,
        trust,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        client=client,
        collected_at=T0 + timedelta(hours=2),
        run_id="test-news",
    )
    assert len(first) == 1
    assert (first[0].feed, first[0].fetched, first[0].written, first[0].skipped) == ("feed-a", 2, 2, 0)
    path = tmp_path / "data/raw/news/2025-01-01.jsonl"
    assert path.exists()
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2

    second = ingest_news(
        config,
        trust,
        start_utc=start,
        end_utc=end,
        base_dir=tmp_path,
        client=client,
        collected_at=T0 + timedelta(hours=3),
        run_id="test-news-2",
    )
    assert (second[0].written, second[0].skipped) == (0, 2)
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2
    stored = read_raw_posts(tmp_path / "data/raw", source_types=["news"])
    assert len(stored) == 2
    assert {post.source_type for post in stored} == {"news"}


def test_ingest_news_no_feeds_skips_visibly(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    config = AppConfig.model_validate(
        __import__("yaml").safe_load(
            (Path(__file__).resolve().parents[1] / "config/config.yaml").read_text(encoding="utf-8")
        )
    )
    trust = SourceTrustConfig.model_validate(
        {
            "news_tiers": {"tier_1": 1.0, "tier_2": 0.7},
            "feeds": [],
            "crowd": {"default": 0.5, "subreddits": {}},
            "influencer": {"default": 0.8},
        }
    )
    with caplog.at_level("WARNING"):
        summaries = ingest_news(
            config,
            trust,
            start_utc=T0 - timedelta(hours=1),
            end_utc=T0 + timedelta(hours=1),
            base_dir=tmp_path,
            run_id="test-empty",
        )
    assert summaries == []
    assert "no approved enabled news feeds" in caplog.text
