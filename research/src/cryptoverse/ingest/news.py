"""RSS/Atom news ingestion.

Only feeds explicitly listed (and enabled) in ``config/source_trust.yaml`` are
read. Each feed must declare an English language; entries without a timezone-
aware publish timestamp are skipped rather than assigned an invented time.
"""

from __future__ import annotations

import hashlib
import random
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from ..config import AppConfig, FeedConfig, NewsSourceConfig, SourceTrustConfig
from ..schemas import RawPost
from ..utils.logging import get_logger, new_run_id
from ..utils.time import utc_now
from .common import extract_coins, strip_html
from .http import HttpResponse, Transport, default_get_transport
from .storage import append_raw_posts


class NewsError(RuntimeError):
    """Raised when a feed cannot be fetched or parsed."""


@dataclass(frozen=True)
class FeedIngestSummary:
    feed: str
    fetched: int
    written: int
    skipped: int
    error: str | None = None


@dataclass(frozen=True)
class _Entry:
    entry_id: str
    title: str
    summary: str
    link: str
    published: datetime


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(element: ET.Element, names: Sequence[str]) -> ET.Element | None:
    for child in element:
        if _local(child.tag) in names:
            return child
    return None


def _text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    value = "".join(element.itertext())
    return " ".join(value.split())


def _entry_link(entry: ET.Element) -> str:
    links = [child for child in entry if _local(child.tag) == "link"]
    for link in links:
        href = (link.get("href") or "").strip()
        if href and link.get("rel") in (None, "alternate"):
            return href
    for link in links:
        href = (link.get("href") or "").strip()
        if href:
            return href
        text = _text(link)
        if text:
            return text
    return ""


def _parse_published(value: str) -> datetime | None:
    text = value.strip()
    if not text:
        return None
    parsed: datetime | None = None
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            iso = text[:-1] + "+00:00" if text.endswith("Z") else text
            parsed = datetime.fromisoformat(iso)
        except ValueError:
            return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


def parse_feed_entries(xml_bytes: bytes) -> list[_Entry]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise NewsError(f"invalid feed XML: {exc}") from exc

    root_name = _local(root.tag)
    if root_name == "feed":
        raw_entries = [child for child in root if _local(child.tag) == "entry"]
    else:
        channel = _child(root, ("channel",))
        container = channel if channel is not None else root
        raw_entries = [child for child in container if _local(child.tag) == "item"]
        if not raw_entries:
            raw_entries = [child for child in root if _local(child.tag) == "item"]

    entries: list[_Entry] = []
    for entry in raw_entries:
        title = strip_html(_text(_child(entry, ("title",))))
        summary_element = _child(entry, ("description", "summary", "content", "encoded"))
        summary = strip_html(_text(summary_element))
        link = _entry_link(entry)
        raw_id = _text(_child(entry, ("guid", "id")))
        published_element = _child(entry, ("pubDate", "published", "updated"))
        published = _parse_published(_text(published_element))
        if published is None:
            continue
        if not title and not summary:
            continue
        if not raw_id:
            digest_source = f"{title}|{link}|{published.isoformat()}|{summary}"
            raw_id = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()[:32]
        entries.append(
            _Entry(
                entry_id=raw_id,
                title=title,
                summary=summary,
                link=link or raw_id,
                published=published,
            )
        )
    return entries


def parse_feed_to_posts(
    xml_bytes: bytes,
    feed: FeedConfig,
    coins: Sequence[str],
    collected_at: datetime,
) -> list[RawPost]:
    """Convert feed XML into validated raw post records (one per mentioned coin)."""
    posts: list[RawPost] = []
    for entry in parse_feed_entries(xml_bytes):
        parts = [entry.title] if entry.title else []
        if entry.summary and entry.summary != entry.title:
            parts.append(entry.summary)
        text = "\n\n".join(parts)
        if not text:
            continue
        mentioned = extract_coins(text, coins)
        if not mentioned:
            continue
        for coin in mentioned:
            posts.append(
                RawPost(
                    post_id=f"rss:{feed.name}:{entry.entry_id}:{coin}",
                    timestamp_utc=entry.published,
                    source_type="news",
                    platform="rss",
                    coin=coin,
                    text=text,
                    # The configured feed name is the outlet id used for trust lookups.
                    author_id=feed.name,
                    account_created_utc=None,
                    followers=None,
                    karma=None,
                    subreddit=None,
                    engagement={"likes": 0, "reposts": 0, "replies": 0},
                    engagement_collected_at_utc=None,
                    lang=feed.language,
                    url_or_id=entry.link,
                    collected_at_utc=collected_at,
                )
            )
    return posts


class RssNewsClient:
    """Fetch RSS/Atom XML with retry/backoff."""

    def __init__(
        self,
        config: NewsSourceConfig,
        *,
        transport: Transport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rand: Callable[[], float] = random.random,
    ) -> None:
        self._config = config
        self._transport = transport or default_get_transport
        self._sleep = sleep
        self._rand = rand
        self._logger = get_logger("cryptoverse.ingest.news")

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

    def fetch(self, url: str) -> bytes:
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
                return response.body

            retryable = response.status == 0 or response.status in {418, 429} or 500 <= response.status < 600
            if not retryable or attempt >= self._config.max_retries:
                raise NewsError(f"feed request failed (status {response.status}): {error_text}")

            delay = self._retry_delay(attempt, response.headers)
            self._logger.warning(
                "feed request failed with status %s; retry %d/%d in %.2fs",
                response.status,
                attempt + 1,
                self._config.max_retries,
                delay,
            )
            self._sleep(delay)
            attempt += 1


def ingest_news(
    config: AppConfig,
    trust_config: SourceTrustConfig,
    *,
    start_utc: datetime,
    end_utc: datetime,
    base_dir: Path,
    client: RssNewsClient | None = None,
    collected_at: datetime | None = None,
    run_id: str | None = None,
) -> list[FeedIngestSummary]:
    """Fetch approved news feeds, filter to [start, end), and append raw posts."""
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start and end must be timezone-aware UTC")
    if end_utc <= start_utc:
        raise ValueError("end must be after start")
    if not config.sources.news.enabled:
        return []

    feeds = [feed for feed in trust_config.feeds if feed.enabled]
    logger = get_logger("cryptoverse.ingest.news", run_id=run_id or new_run_id("news"))
    if not feeds:
        logger.warning("no approved enabled news feeds in source_trust.yaml; skipping news ingestion")
        return []

    rss_client = client or RssNewsClient(config.sources.news)
    raw_dir = base_dir / config.data.raw_dir
    collected = collected_at or utc_now()
    coins = config.data.coins

    summaries: list[FeedIngestSummary] = []
    for feed in feeds:
        try:
            xml_bytes = rss_client.fetch(feed.url)
            posts = parse_feed_to_posts(xml_bytes, feed, coins, collected)
        except (NewsError, ValueError) as exc:
            logger.error("news feed %s failed: %s", feed.name, exc)
            summaries.append(
                FeedIngestSummary(feed=feed.name, fetched=0, written=0, skipped=0, error=str(exc))
            )
            continue

        in_window = [post for post in posts if start_utc <= post.timestamp_utc < end_utc]
        result = append_raw_posts(raw_dir, in_window)
        summaries.append(
            FeedIngestSummary(
                feed=feed.name,
                fetched=len(posts),
                written=result.written,
                skipped=result.skipped,
            )
        )
        logger.info(
            "news feed %s: parsed=%d in_window=%d written=%d skipped=%d",
            feed.name,
            len(posts),
            len(in_window),
            result.written,
            result.skipped,
        )
    return summaries
