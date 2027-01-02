"""Reddit crowd-stream ingestion through the official OAuth API.

This module never scrapes HTML. It expects approved OAuth credentials in the
environment (``REDDIT_CLIENT_ID``, ``REDDIT_CLIENT_SECRET`` and
``REDDIT_USER_AGENT``), caches author profile data (age and karma) to respect
rate limits, and records the engagement snapshot collection time for every
post. It is injectable for tests so no live network or credentials are needed.
"""

from __future__ import annotations

import base64
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..config import AppConfig, RedditSourceConfig
from ..schemas import RawPost
from ..utils.logging import get_logger, new_run_id
from ..utils.time import format_utc, parse_iso_utc, utc_now
from .common import extract_coins
from .http import HttpResponse
from .storage import append_raw_posts

RedditTransport = Callable[[str, str, dict[str, str], bytes | None, float], HttpResponse]


class RedditError(RuntimeError):
    """Raised when the Reddit API fails or is misconfigured."""


class RedditCredentialsError(RedditError):
    """Raised when Reddit OAuth credentials are missing."""


class RedditNotFound(RedditError):
    """Raised when a Reddit user or resource does not exist."""


@dataclass(frozen=True)
class RedditIngestSummary:
    subreddit: str
    fetched: int
    written: int
    skipped: int
    error: str | None = None
    mock: bool = False


def mock_reddit_posts(
    config: AppConfig,
    start_utc: datetime,
    end_utc: datetime,
    *,
    collected_at: datetime,
) -> list[RawPost]:
    """Generate deterministic, clearly labelled synthetic Reddit fixtures.

    These records exist only to exercise the local pipeline without approved
    Reddit access. They use ``platform='reddit_mock'`` and ``post_id`` and text
    prefixes marking them as synthetic; no network or credentials are used.
    """
    if end_utc <= start_utc:
        raise ValueError("end must be after start")
    subreddits = list(config.sources.reddit.subreddits) or ["CryptoCurrency"]
    duration = end_utc - start_utc
    duration_days = duration.total_seconds() / 86400.0
    sample_count = min(30, max(1, int(duration_days) + (1 if duration_days % 1 else 0)))
    step = duration / sample_count
    posts: list[RawPost] = []
    coin_names = {
        "BTC": "Bitcoin (BTC)",
        "ETH": "Ethereum (ETH)",
        "SOL": "Solana (SOL)",
        "BNB": "BNB",
        "XRP": "XRP",
        "DOGE": "Dogecoin (DOGE)",
    }
    for subreddit in subreddits:
        for coin in config.data.coins:
            label = coin_names.get(coin, coin)
            for row_index in range(sample_count):
                timestamp = start_utc + step * row_index + step / 2
                if timestamp >= end_utc:
                    timestamp = end_utc - timedelta(seconds=1)
                author = f"mock_{str(subreddit).lower()}_{str(coin).lower()}"
                token = f"{subreddit}:{coin}:{row_index}"
                engagement_likes = 5 + (row_index % 5)
                replies = 1 + (row_index % 3)
                posts.append(
                    RawPost(
                        post_id=f"mock-reddit:{token}",
                        timestamp_utc=timestamp,
                        source_type="crowd",
                        platform="reddit_mock",
                        coin=coin,
                        text=(
                            f"[SYNTHETIC MOCK REDDIT - NOT REAL DATA] Deterministic test "
                            f"discussion about {label} generated without network access."
                        ),
                        author_id=author,
                        account_created_utc=timestamp - timedelta(days=365),
                        followers=None,
                        karma=1000,
                        subreddit=str(subreddit),
                        engagement={
                            "likes": engagement_likes,
                            "reposts": 0,
                            "replies": replies,
                        },
                        engagement_collected_at_utc=min(
                            timestamp + timedelta(minutes=5),
                            collected_at,
                        ),
                        lang="en",
                        url_or_id=f"mock://reddit/r/{subreddit}/mock/{coin.lower()}/{row_index}",
                        collected_at_utc=collected_at,
                    )
                )
    return posts


def _ingest_reddit_mock(
    config: AppConfig,
    *,
    start_utc: datetime,
    end_utc: datetime,
    base_dir: Path,
    run_id: str | None,
    collected_at: datetime | None,
) -> list[RedditIngestSummary]:
    logger = get_logger("cryptoverse.ingest.reddit", run_id=run_id or new_run_id("reddit-mock"))
    logger.warning(
        "Reddit mock mode active: generating deterministic synthetic fixtures; "
        "no network calls, no OAuth credentials, NOT real Reddit data"
    )
    subreddits = list(config.sources.reddit.subreddits) or ["CryptoCurrency"]
    collected = collected_at or end_utc
    raw_dir = base_dir / config.data.raw_dir
    summaries: list[RedditIngestSummary] = []
    for subreddit in subreddits:
        sub_config = config.model_copy(
            update={
                "sources": config.sources.model_copy(
                    update={
                        "reddit": config.sources.reddit.model_copy(
                            update={"subreddits": [subreddit]}
                        )
                    }
                )
            }
        )
        posts = mock_reddit_posts(sub_config, start_utc, end_utc, collected_at=collected)
        result = append_raw_posts(raw_dir, posts)
        summaries.append(
            RedditIngestSummary(
                subreddit=subreddit,
                fetched=len(posts),
                written=result.written,
                skipped=result.skipped,
                mock=True,
            )
        )
        logger.info(
            "reddit mock r/%s: fetched=%d written=%d skipped=%d (synthetic fixtures)",
            subreddit,
            len(posts),
            result.written,
            result.skipped,
        )
    return summaries


def default_reddit_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> HttpResponse:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response_headers = {key.lower(): value for key, value in response.headers.items()}
            return HttpResponse(int(response.status), response.read(), response_headers)
    except urllib.error.HTTPError as exc:
        response_headers = {key.lower(): value for key, value in (exc.headers.items() if exc.headers else [])}
        return HttpResponse(int(exc.code), exc.read(), response_headers)


def reddit_credentials_from_env() -> tuple[str, str, str]:
    client_id = os.getenv("REDDIT_CLIENT_ID", "").strip()
    client_secret = os.getenv("REDDIT_CLIENT_SECRET", "").strip()
    user_agent = os.getenv("REDDIT_USER_AGENT", "").strip()
    missing = [
        name
        for name, value in (
            ("REDDIT_CLIENT_ID", client_id),
            ("REDDIT_CLIENT_SECRET", client_secret),
            ("REDDIT_USER_AGENT", user_agent),
        )
        if not value
    ]
    if missing:
        raise RedditCredentialsError(f"missing Reddit credentials in environment: {', '.join(missing)}")
    return client_id, client_secret, user_agent


def load_user_cache(path: Path) -> dict[str, dict[str, object]]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Reddit user cache must contain an object: {path}")
    return data


def save_user_cache(path: Path, cache: dict[str, dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


class RedditClient:
    """Official Reddit OAuth client with caching, rate limiting and backoff."""

    def __init__(
        self,
        config: RedditSourceConfig,
        client_id: str,
        client_secret: str,
        user_agent: str,
        *,
        transport: RedditTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rand: Callable[[], float] = random.random,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        if not client_id or not client_secret or not user_agent:
            raise RedditCredentialsError("Reddit client_id, client_secret and user_agent are required")
        self._config = config
        self._client_id = client_id
        self._client_secret = client_secret
        self._user_agent = user_agent
        self._transport = transport or default_reddit_transport
        self._sleep = sleep
        self._rand = rand
        self._monotonic = monotonic
        self._now = now
        self._token: str | None = None
        self._token_expires_at: datetime | None = None
        self._last_request_at: float | None = None
        self._logger = get_logger("cryptoverse.ingest.reddit")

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

    def _wait_for_rate_limit(self) -> None:
        interval = 60.0 / float(self._config.max_requests_per_minute)
        if self._last_request_at is not None:
            elapsed = self._monotonic() - self._last_request_at
            wait = interval - elapsed
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._monotonic()

    def _send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
    ) -> HttpResponse:
        self._wait_for_rate_limit()
        attempt = 0
        while True:
            error_text = ""
            try:
                response = self._transport(method, url, headers, body, float(self._config.request_timeout_seconds))
            except OSError as exc:
                response = HttpResponse(0, b"", {})
                error_text = str(exc)
            else:
                error_text = response.body[:300].decode("utf-8", "replace")

            if 200 <= response.status < 300:
                return response
            if response.status == 404:
                raise RedditNotFound(f"Reddit resource not found: {url}")

            retryable = response.status == 0 or response.status in {418, 429} or 500 <= response.status < 600
            if not retryable or attempt >= self._config.max_retries:
                raise RedditError(f"Reddit request failed (status {response.status}): {error_text}")

            delay = self._retry_delay(attempt, response.headers)
            self._logger.warning(
                "Reddit request failed with status %s; retry %d/%d in %.2fs",
                response.status,
                attempt + 1,
                self._config.max_retries,
                delay,
            )
            self._sleep(delay)
            attempt += 1

    def _get_token(self) -> str:
        now = self._now()
        if self._token and self._token_expires_at and now < self._token_expires_at:
            return self._token

        basic = base64.b64encode(f"{self._client_id}:{self._client_secret}".encode()).decode("ascii")
        headers = {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": self._user_agent,
            "Accept": "application/json",
        }
        response = self._send("POST", self._config.token_url, headers, b"grant_type=client_credentials")
        try:
            payload = json.loads(response.body)
        except json.JSONDecodeError as exc:
            raise RedditError("Reddit token endpoint returned invalid JSON") from exc
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise RedditError("Reddit token response did not include access_token")
        expires_in = payload.get("expires_in", 3600)
        try:
            expires_seconds = float(expires_in)
        except (TypeError, ValueError):
            expires_seconds = 3600.0
        self._token = token
        self._token_expires_at = now + timedelta(seconds=max(0.0, expires_seconds - 60.0))
        return token

    def _request_json(self, path: str, params: dict[str, object] | None = None) -> dict:
        token = self._get_token()
        url = f"{self._config.base_url.rstrip('/')}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        headers = {
            "Authorization": f"Bearer {token}",
            "User-Agent": self._user_agent,
            "Accept": "application/json",
        }
        response = self._send("GET", url, headers, None)
        try:
            payload = json.loads(response.body)
        except json.JSONDecodeError as exc:
            raise RedditError("Reddit API returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise RedditError("Reddit API returned an unexpected payload")
        return payload

    def get_user_info(
        self,
        username: str,
        cache: dict[str, dict[str, object]],
    ) -> dict[str, object] | None:
        cached = cache.get(username)
        if isinstance(cached, dict) and "account_created_utc" in cached and "karma" in cached:
            return cached
        try:
            payload = self._request_json(f"/user/{urllib.parse.quote(username, safe='')}/about")
        except RedditNotFound:
            return None
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        created = data.get("created_utc")
        try:
            created_dt = datetime.fromtimestamp(float(created), tz=UTC)
        except (TypeError, ValueError, OSError):
            return None
        link_karma = data.get("link_karma", 0)
        comment_karma = data.get("comment_karma", 0)
        total_karma = data.get("total_karma")
        try:
            if total_karma is not None:
                karma = int(total_karma)
            else:
                karma = int(link_karma) + int(comment_karma)
        except (TypeError, ValueError):
            karma = 0
        info: dict[str, object] = {
            "account_created_utc": format_utc(created_dt),
            "karma": max(0, karma),
        }
        cache[username] = info
        return info

    def fetch_subreddit_posts(
        self,
        subreddit: str,
        coins: Sequence[str],
        start_utc: datetime,
        end_utc: datetime,
        *,
        collected_at: datetime,
        cache: dict[str, dict[str, object]],
    ) -> list[RawPost]:
        posts: list[RawPost] = []
        after: str | None = None
        seen_after: set[str] = set()
        stop = False
        while not stop:
            params: dict[str, object] = {"limit": 100, "raw_json": 1}
            if after:
                params["after"] = after
            payload = self._request_json(f"/r/{urllib.parse.quote(subreddit, safe='')}/new", params)
            listing = payload.get("data")
            children = listing.get("children") if isinstance(listing, dict) else None
            if not isinstance(children, list) or not children:
                break
            next_after = listing.get("after") if isinstance(listing, dict) else None

            for child in children:
                data = child.get("data") if isinstance(child, dict) else None
                if not isinstance(data, dict):
                    continue
                try:
                    created = datetime.fromtimestamp(float(data["created_utc"]), tz=UTC)
                except (KeyError, TypeError, ValueError, OSError):
                    continue
                if created < start_utc:
                    stop = True
                    continue
                if created >= end_utc:
                    continue

                author = str(data.get("author") or "").strip()
                if not author or author in {"[deleted]", "AutoModerator"}:
                    continue
                reddit_id = str(data.get("id") or "").strip()
                if not reddit_id:
                    continue
                title = str(data.get("title") or "").strip()
                selftext = str(data.get("selftext") or "").strip()
                text = "\n\n".join(part for part in (title, selftext) if part)
                if not text:
                    continue
                mentioned = extract_coins(text, coins)
                if not mentioned:
                    continue
                user_info = self.get_user_info(author, cache)
                if user_info is None:
                    self._logger.warning(
                        "skipping Reddit post %s: author profile unavailable for %s",
                        reddit_id,
                        author,
                    )
                    continue

                permalink = str(data.get("permalink") or "")
                if permalink.startswith("/"):
                    url_or_id = f"https://www.reddit.com{permalink}"
                else:
                    url_or_id = permalink or f"https://www.reddit.com/comments/{reddit_id}"
                score = max(0, int(data.get("score") or 0))
                comments = max(0, int(data.get("num_comments") or 0))
                post_subreddit = str(data.get("subreddit") or subreddit)
                for coin in mentioned:
                    posts.append(
                        RawPost(
                            post_id=f"reddit:{reddit_id}:{coin}",
                            timestamp_utc=created,
                            source_type="crowd",
                            platform="reddit",
                            coin=coin,
                            text=text,
                            author_id=author,
                            account_created_utc=parse_iso_utc(str(user_info["account_created_utc"])),
                            followers=None,
                            karma=int(user_info["karma"]),
                            subreddit=post_subreddit,
                            engagement={"likes": score, "reposts": 0, "replies": comments},
                            engagement_collected_at_utc=collected_at,
                            lang=self._config.language,
                            url_or_id=url_or_id,
                            collected_at_utc=collected_at,
                        )
                    )

            if not next_after or stop:
                break
            if str(next_after) in seen_after:
                break
            seen_after.add(str(next_after))
            after = str(next_after)
        return posts


def ingest_reddit(
    config: AppConfig,
    *,
    start_utc: datetime,
    end_utc: datetime,
    base_dir: Path,
    client: RedditClient | None = None,
    collected_at: datetime | None = None,
    run_id: str | None = None,
) -> list[RedditIngestSummary]:
    """Fetch configured subreddits, append raw posts and return summaries."""
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start and end must be timezone-aware UTC")
    if end_utc <= start_utc:
        raise ValueError("end must be after start")
    if config.sources.reddit.mock:
        return _ingest_reddit_mock(
            config,
            start_utc=start_utc,
            end_utc=end_utc,
            base_dir=base_dir,
            run_id=run_id,
            collected_at=collected_at,
        )
    if not config.sources.reddit.enabled:
        return []

    logger = get_logger("cryptoverse.ingest.reddit", run_id=run_id or new_run_id("reddit"))
    subreddits = list(config.sources.reddit.subreddits)
    if not subreddits:
        logger.warning("no subreddits configured; skipping Reddit ingestion")
        return []

    if client is None:
        client_id, client_secret, user_agent = reddit_credentials_from_env()
        client = RedditClient(config.sources.reddit, client_id, client_secret, user_agent)

    cache_path = base_dir / config.data.interim_dir / config.sources.reddit.user_cache_file
    cache = load_user_cache(cache_path)
    cached_before = set(cache)
    raw_dir = base_dir / config.data.raw_dir
    collected = collected_at or utc_now()

    summaries: list[RedditIngestSummary] = []
    try:
        for subreddit in subreddits:
            try:
                posts = client.fetch_subreddit_posts(
                    subreddit,
                    config.data.coins,
                    start_utc,
                    end_utc,
                    collected_at=collected,
                    cache=cache,
                )
                result = append_raw_posts(raw_dir, posts)
                summaries.append(
                    RedditIngestSummary(
                        subreddit=subreddit,
                        fetched=len(posts),
                        written=result.written,
                        skipped=result.skipped,
                    )
                )
                logger.info(
                    "reddit r/%s: fetched=%d written=%d skipped=%d",
                    subreddit,
                    len(posts),
                    result.written,
                    result.skipped,
                )
            except RedditError as exc:
                logger.error("reddit r/%s failed: %s", subreddit, exc)
                summaries.append(
                    RedditIngestSummary(
                        subreddit=subreddit,
                        fetched=0,
                        written=0,
                        skipped=0,
                        error=str(exc),
                    )
                )
    finally:
        if set(cache) != cached_before or not cache_path.exists():
            save_user_cache(cache_path, cache)
    return summaries
