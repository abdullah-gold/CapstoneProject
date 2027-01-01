"""Optional X influencer ingestion with a hard read-budget guard.

The stream is disabled by default. When enabled, only accounts listed in
``config/influencers.yaml`` are read, and the guard stops before any read would
exceed ``max_reads_per_day`` or ``max_total_reads``. Every attempt to exceed
the budget is logged. No live network access is needed for tests.
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from ..config import AppConfig, InfluencerListConfig
from ..schemas import RawPost
from ..utils.logging import get_logger, new_run_id
from ..utils.time import format_utc, parse_iso_utc, utc_now
from .common import extract_coins
from .http import HttpResponse
from .storage import append_raw_posts

XTransport = Callable[[str, dict[str, str], float], HttpResponse]


class XError(RuntimeError):
    """Raised when the X API fails or is misconfigured."""


class XCredentialsError(XError):
    """Raised when X_BEARER_TOKEN is missing while the stream is enabled."""


class XBudgetExceeded(RuntimeError):
    """Raised when no reads remain under the configured X budget."""


@dataclass(frozen=True)
class XUser:
    handle: str
    user_id: str
    account_created_utc: datetime | None
    followers: int | None
    following: int | None


@dataclass(frozen=True)
class XTweet:
    tweet_id: str
    timestamp_utc: datetime
    text: str
    lang: str
    likes: int = 0
    reposts: int = 0
    replies: int = 0


@dataclass(frozen=True)
class XIngestSummary:
    handle: str
    fetched: int
    written: int
    skipped: int
    stopped_by_budget: bool = False
    error: str | None = None


class XBudgetGuard:
    """Persistent daily/total read budget for X ingestion."""

    def __init__(
        self,
        *,
        max_reads_per_day: int,
        max_total_reads: int,
        usage_path: Path,
        today: date,
        logger=None,
    ) -> None:
        self._max_per_day = int(max_reads_per_day)
        self._max_total = int(max_total_reads)
        self._path = Path(usage_path)
        self._today = today
        self._logger = logger or get_logger("cryptoverse.ingest.influencers")
        self._state = self._load()
        if self._state["date"] != today.isoformat():
            self._state = {"date": today.isoformat(), "reads_today": 0, "reads_total": self._state["reads_total"]}
            self._save()

    def _load(self) -> dict[str, object]:
        if self._path.exists():
            payload = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                return {
                    "date": str(payload.get("date", "")),
                    "reads_today": int(payload.get("reads_today", 0)),
                    "reads_total": int(payload.get("reads_total", 0)),
                }
        return {"date": self._today.isoformat(), "reads_today": 0, "reads_total": 0}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(self._path.suffix + ".tmp")
        temporary.write_text(json.dumps(self._state, indent=2, sort_keys=True), encoding="utf-8")
        temporary.replace(self._path)

    @property
    def reads_today(self) -> int:
        return int(self._state["reads_today"])

    @property
    def reads_total(self) -> int:
        return int(self._state["reads_total"])

    @property
    def remaining(self) -> int:
        by_day = max(0, self._max_per_day - self.reads_today)
        by_total = max(0, self._max_total - self.reads_total)
        return min(by_day, by_total)

    def consume(self, count: int = 1) -> None:
        if count <= 0:
            return
        if count > self.remaining:
            self._logger.warning(
                "X budget exhausted: requested %d reads, %d remaining (day cap %d, total cap %d)",
                count,
                self.remaining,
                self._max_per_day,
                self._max_total,
            )
            raise XBudgetExceeded(
                f"X read budget exceeded: requested {count}, remaining {self.remaining} "
                f"(max_reads_per_day={self._max_per_day}, max_total_reads={self._max_total})"
            )
        self._state["reads_today"] = int(self._state["reads_today"]) + count
        self._state["reads_total"] = int(self._state["reads_total"]) + count
        self._save()


def default_x_transport(url: str, headers: dict[str, str], timeout: float) -> HttpResponse:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            response_headers = {key.lower(): value for key, value in response.headers.items()}
            return HttpResponse(int(response.status), response.read(), response_headers)
    except urllib.error.HTTPError as exc:
        response_headers = {key.lower(): value for key, value in (exc.headers.items() if exc.headers else [])}
        return HttpResponse(int(exc.code), exc.read(), response_headers)


class XClient:
    """Minimal official X API v2 client used only for listed accounts."""

    def __init__(
        self,
        config,
        bearer_token: str,
        *,
        transport: XTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rand: Callable[[], float] = random.random,
    ) -> None:
        if not bearer_token:
            raise XCredentialsError("X_BEARER_TOKEN is required when sources.influencer.enabled is true")
        self._config = config
        self._bearer_token = bearer_token
        self._transport = transport or default_x_transport
        self._sleep = sleep
        self._rand = rand
        self._logger = get_logger("cryptoverse.ingest.x")

    def _get_json(self, path: str, params: dict[str, object]) -> dict:
        url = f"{self._config.base_url.rstrip('/')}{path}?{urllib.parse.urlencode(params)}"
        headers = {
            "Authorization": f"Bearer {self._bearer_token}",
            "Accept": "application/json",
            "User-Agent": "cryptoverse-research/0.1",
        }
        attempt = 0
        while True:
            try:
                response = self._transport(url, headers, float(self._config.request_timeout_seconds))
            except OSError as exc:
                response = HttpResponse(0, b"", {})
                error_text = str(exc)
            else:
                error_text = response.body[:300].decode("utf-8", "replace")
            if 200 <= response.status < 300:
                try:
                    payload = json.loads(response.body)
                except json.JSONDecodeError as exc:
                    raise XError("X API returned invalid JSON") from exc
                if not isinstance(payload, dict):
                    raise XError("X API returned an unexpected payload")
                return payload
            retryable = response.status == 0 or response.status == 429 or 500 <= response.status < 600
            if not retryable or attempt >= 3:
                raise XError(f"X request failed (status {response.status}): {error_text}")
            retry_after = response.headers.get("retry-after") or response.headers.get("Retry-After")
            try:
                delay = max(0.0, float(retry_after)) if retry_after is not None else 2.0**attempt
            except ValueError:
                delay = 2.0**attempt
            delay *= 0.5 + 0.5 * self._rand()
            self._sleep(delay)
            attempt += 1

    def fetch_user(self, handle: str) -> XUser:
        params = {"user.fields": "created_at,public_metrics"}
        payload = self._get_json(f"/users/by/username/{urllib.parse.quote(handle, safe='')}", params)
        data = payload.get("data")
        if not isinstance(data, dict) or not data.get("id"):
            raise XError(f"X user lookup failed for @{handle}")
        created_at = data.get("created_at")
        created_dt = parse_iso_utc(created_at) if isinstance(created_at, str) and created_at else None
        metrics = data.get("public_metrics") if isinstance(data.get("public_metrics"), dict) else {}
        followers = metrics.get("followers_count")
        following = metrics.get("following_count")
        return XUser(
            handle=handle,
            user_id=str(data["id"]),
            account_created_utc=created_dt,
            followers=int(followers) if isinstance(followers, (int, float)) else None,
            following=int(following) if isinstance(following, (int, float)) else None,
        )

    def fetch_posts(
        self,
        user: XUser,
        start_utc: datetime,
        end_utc: datetime,
        max_results: int,
    ) -> list[XTweet]:
        limit = max(5, min(100, max_results))
        params: dict[str, object] = {
            "max_results": limit,
            "start_time": format_utc(start_utc),
            "end_time": format_utc(end_utc),
            "tweet.fields": "created_at,public_metrics,lang",
        }
        payload = self._get_json(f"/users/{user.user_id}/tweets", params)
        rows = payload.get("data")
        if not isinstance(rows, list):
            return []
        tweets: list[XTweet] = []
        for row in rows:
            if not isinstance(row, dict) or not row.get("id"):
                continue
            created_at = row.get("created_at")
            if not isinstance(created_at, str) or not created_at:
                continue
            metrics = row.get("public_metrics") if isinstance(row.get("public_metrics"), dict) else {}
            tweets.append(
                XTweet(
                    tweet_id=str(row["id"]),
                    timestamp_utc=parse_iso_utc(created_at),
                    text=str(row.get("text") or ""),
                    lang=str(row.get("lang") or ""),
                    likes=max(0, int(metrics.get("like_count") or 0)),
                    reposts=max(0, int(metrics.get("retweet_count") or 0)),
                    replies=max(0, int(metrics.get("reply_count") or 0)),
                )
            )
        return tweets


def ingest_influencers(
    config: AppConfig,
    influencer_config: InfluencerListConfig,
    *,
    start_utc: datetime,
    end_utc: datetime,
    base_dir: Path,
    client: XClient | None = None,
    collected_at: datetime | None = None,
    run_id: str | None = None,
) -> list[XIngestSummary]:
    """Read listed X accounts and append influencer posts under the budget guard."""
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start and end must be timezone-aware UTC")
    if end_utc <= start_utc:
        raise ValueError("end must be after start")
    logger = get_logger("cryptoverse.ingest.influencers", run_id=run_id or new_run_id("influencers"))
    if not config.sources.influencer.enabled:
        logger.info("influencer stream disabled in config.yaml; skipping")
        return []
    accounts = list(influencer_config.accounts)
    if not accounts:
        logger.warning("influencer stream enabled but config/influencers.yaml has no accounts; skipping")
        return []

    collected = collected_at or utc_now()
    today = collected.astimezone(UTC).date()
    usage_path = base_dir / config.data.interim_dir / config.sources.influencer.budget_file
    guard = XBudgetGuard(
        max_reads_per_day=config.influencer.budget.max_reads_per_day,
        max_total_reads=config.influencer.budget.max_total_reads,
        usage_path=usage_path,
        today=today,
        logger=logger,
    )
    logger.info(
        "X budget: reads_today=%d reads_total=%d remaining=%d (caps: day=%d total=%d)",
        guard.reads_today,
        guard.reads_total,
        guard.remaining,
        config.influencer.budget.max_reads_per_day,
        config.influencer.budget.max_total_reads,
    )
    if guard.remaining <= 0:
        logger.warning(
            "X budget exhausted before ingestion started (remaining=0, max_reads_per_day=%d, max_total_reads=%d)",
            config.influencer.budget.max_reads_per_day,
            config.influencer.budget.max_total_reads,
        )
        return []

    if client is None:
        bearer = os.getenv("X_BEARER_TOKEN", "").strip()
        if not bearer:
            raise XCredentialsError("X_BEARER_TOKEN is required when sources.influencer.enabled is true")
        client = XClient(config.sources.influencer, bearer)

    raw_dir = base_dir / config.data.raw_dir
    summaries: list[XIngestSummary] = []
    # X user-tweet listings require max_results >= 5. Stop before requesting
    # when fewer than 5 reads remain so the budget is never exceeded.
    minimum_request = 5
    for account in accounts:
        if guard.remaining < minimum_request:
            logger.warning(
                "X budget remaining=%d is below the minimum request size of %d; stopping ingestion",
                guard.remaining,
                minimum_request,
            )
            break
        try:
            user = client.fetch_user(account.handle)
            requested = min(guard.remaining, config.sources.influencer.max_results_per_request)
            tweets = client.fetch_posts(user, start_utc, end_utc, requested)
            allowed = min(len(tweets), guard.remaining)
            if allowed < len(tweets):
                logger.warning(
                    "X API returned %d posts for @%s but only %d budget reads remain; trimming and stopping",
                    len(tweets),
                    account.handle,
                    guard.remaining,
                )
            tweets = tweets[:allowed]
            guard.consume(len(tweets))
            fetched_posts = 0
            posts_to_store: list[RawPost] = []
            for tweet in tweets:
                fetched_posts += 1
                if not start_utc <= tweet.timestamp_utc < end_utc:
                    continue
                if tweet.lang != "en" or not tweet.text.strip():
                    continue
                mentioned = extract_coins(tweet.text, config.data.coins)
                if not mentioned:
                    continue
                for coin in mentioned:
                    posts_to_store.append(
                        RawPost(
                            post_id=f"x:{tweet.tweet_id}:{coin}",
                            timestamp_utc=tweet.timestamp_utc,
                            source_type="influencer",
                            platform="x",
                            coin=coin,
                            text=tweet.text,
                            author_id=account.handle,
                            account_created_utc=user.account_created_utc,
                            followers=user.followers,
                            following=user.following,
                            karma=None,
                            subreddit=None,
                            engagement={
                                "likes": tweet.likes,
                                "reposts": tweet.reposts,
                                "replies": tweet.replies,
                            },
                            engagement_collected_at_utc=collected,
                            lang=tweet.lang,
                            url_or_id=f"https://x.com/{account.handle}/status/{tweet.tweet_id}",
                            collected_at_utc=collected,
                        )
                    )
            result = append_raw_posts(raw_dir, posts_to_store)
            summaries.append(
                XIngestSummary(
                    handle=account.handle,
                    fetched=fetched_posts,
                    written=result.written,
                    skipped=result.skipped,
                )
            )
            logger.info(
                "x @%s: reads=%d raw_posts=%d written=%d skipped=%d budget_remaining=%d",
                account.handle,
                fetched_posts,
                len(posts_to_store),
                result.written,
                result.skipped,
                guard.remaining,
            )
            if guard.remaining < minimum_request:
                logger.warning(
                    "X budget remaining=%d is below the minimum request size of %d; stopping ingestion",
                    guard.remaining,
                    minimum_request,
                )
                break
        except XBudgetExceeded as exc:
            logger.warning("X budget guard stopped ingestion: %s", exc)
            summaries.append(
                XIngestSummary(
                    handle=account.handle,
                    fetched=0,
                    written=0,
                    skipped=0,
                    stopped_by_budget=True,
                    error=str(exc),
                )
            )
            break
        except XError as exc:
            logger.error("x @%s failed: %s", account.handle, exc)
            summaries.append(
                XIngestSummary(
                    handle=account.handle,
                    fetched=0,
                    written=0,
                    skipped=0,
                    error=str(exc),
                )
            )
    return summaries
