"""Per-source status reporting without making any network calls."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from ..config import AppConfig, InfluencerListConfig, SourceTrustConfig

SOURCE_STATUS_VALUES = ("working", "disabled", "awaiting_credentials", "mock", "error")


def _entry(status: str, detail: str) -> dict[str, str]:
    if status not in SOURCE_STATUS_VALUES:
        raise ValueError(f"unsupported source status: {status}")
    return {"status": status, "detail": detail}


def _missing_env(environ: Mapping[str, str], names: tuple[str, ...]) -> list[str]:
    return [name for name in names if not str(environ.get(name, "")).strip()]


def source_statuses(
    config: AppConfig,
    *,
    trust_config: SourceTrustConfig | None = None,
    influencer_config: InfluencerListConfig | None = None,
    environ: Mapping[str, str] | None = None,
    errors: Mapping[str, str] | None = None,
) -> dict[str, dict[str, str]]:
    """Return status indicators for every configured source.

    Status values are ``working``, ``disabled``, ``awaiting_credentials``,
    ``mock`` or ``error``. Missing credentials are reported here and in CLI
    output/API health instead of crashing the process.
    """
    env = os.environ if environ is None else environ
    reported_errors = dict(errors or {})

    def errored(name: str) -> dict[str, str] | None:
        message = reported_errors.get(name)
        if message:
            return _entry("error", str(message))
        return None

    statuses: dict[str, dict[str, str]] = {}

    error = errored("binance")
    if error is not None:
        statuses["binance"] = error
    elif not config.sources.binance.enabled:
        statuses["binance"] = _entry("disabled", "disabled in config.yaml")
    else:
        statuses["binance"] = _entry(
            "working",
            f"public Binance REST enabled for {len(config.data.coins)} coin(s) at "
            f"{config.data.frequency}; no API key required",
        )

    error = errored("news")
    if error is not None:
        statuses["news"] = error
    elif not config.sources.news.enabled:
        statuses["news"] = _entry("disabled", "disabled in config.yaml")
    elif trust_config is None:
        statuses["news"] = _entry("error", f"source trust file not loaded: {config.trust_file}")
    else:
        feeds = [feed for feed in trust_config.feeds if feed.enabled]
        if not feeds:
            statuses["news"] = _entry("disabled", "no approved enabled RSS feeds in source_trust.yaml")
        else:
            statuses["news"] = _entry(
                "working",
                f"{len(feeds)} approved public RSS feed(s) enabled: "
                + ", ".join(feed.name for feed in feeds),
            )

    error = errored("reddit")
    if error is not None:
        statuses["reddit"] = error
    elif config.sources.reddit.mock:
        statuses["reddit"] = _entry(
            "mock",
            "deterministic synthetic Reddit fixtures for local testing; no network calls",
        )
    elif not config.sources.reddit.enabled:
        statuses["reddit"] = _entry(
            "disabled",
            "official OAuth collection disabled pending approval/credentials",
        )
    else:
        missing = _missing_env(
            env,
            ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET", "REDDIT_USER_AGENT"),
        )
        if missing:
            statuses["reddit"] = _entry(
                "awaiting_credentials",
                "missing Reddit credentials in environment: " + ", ".join(missing),
            )
        else:
            statuses["reddit"] = _entry("working", "official Reddit OAuth credentials present")

    error = errored("influencer")
    if error is not None:
        statuses["influencer"] = error
    elif not config.sources.influencer.enabled:
        statuses["influencer"] = _entry(
            "disabled",
            "X disabled pending explicit approval, X_BEARER_TOKEN and a non-zero read budget",
        )
    elif config.influencer.budget.max_reads_per_day <= 0 or config.influencer.budget.max_total_reads <= 0:
        statuses["influencer"] = _entry(
            "disabled",
            "X read budget is zero; explicit budget approval is required before any paid request",
        )
    elif missing := _missing_env(env, ("X_BEARER_TOKEN",)):
        statuses["influencer"] = _entry(
            "awaiting_credentials",
            "missing X credentials in environment: " + ", ".join(missing),
        )
    elif influencer_config is None:
        statuses["influencer"] = _entry(
            "error", f"influencer list file not loaded: {config.influencers_file}"
        )
    elif not influencer_config.accounts:
        statuses["influencer"] = _entry("disabled", "no X accounts listed in influencers.yaml")
    else:
        statuses["influencer"] = _entry(
            "working",
            "X API enabled under the persistent read-budget guard",
        )

    error = errored("telegram")
    if error is not None:
        statuses["telegram"] = error
    elif not config.sources.telegram.enabled:
        statuses["telegram"] = _entry(
            "disabled",
            "Telegram placeholder disabled; no network calls; public-channel design pending approval",
        )
    elif missing := _missing_env(env, ("TELEGRAM_BOT_TOKEN",)):
        statuses["telegram"] = _entry(
            "awaiting_credentials",
            "Telegram placeholder enabled but missing environment credentials: " + ", ".join(missing),
        )
    else:
        statuses["telegram"] = _entry(
            "disabled",
            "Telegram public-channel ingestion is an architecture placeholder; no network calls implemented",
        )
    return statuses


def source_status_list(statuses: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Return a JSON-safe copy of statuses."""
    return {
        str(name): {"status": str(value.get("status", "error")), "detail": str(value.get("detail", ""))}
        for name, value in statuses.items()
    }
