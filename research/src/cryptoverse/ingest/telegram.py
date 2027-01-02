"""Disabled Telegram placeholder for future approved public-channel collection.

No network calls are implemented or made. The interface exists so a later
public-channel design can be added behind the same config/CLI source wiring.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..config import AppConfig, TelegramSourceConfig
from ..utils.logging import get_logger, new_run_id


class TelegramError(RuntimeError):
    """Raised when Telegram collection is requested but not available."""


@dataclass(frozen=True)
class TelegramIngestSummary:
    channel: str
    fetched: int = 0
    written: int = 0
    skipped: int = 0
    error: str | None = None


def ingest_telegram(
    config: AppConfig,
    *,
    start_utc: datetime,
    end_utc: datetime,
    base_dir: Path,
    run_id: str | None = None,
) -> list[TelegramIngestSummary]:
    """Placeholder: validate inputs and make no network calls."""
    del base_dir
    if start_utc.tzinfo is None or end_utc.tzinfo is None:
        raise ValueError("start and end must be timezone-aware UTC")
    if end_utc <= start_utc:
        raise ValueError("end must be after start")
    logger = get_logger("cryptoverse.ingest.telegram", run_id=run_id or new_run_id("telegram"))
    telegram: TelegramSourceConfig = config.sources.telegram
    if not telegram.enabled:
        logger.info("telegram source disabled placeholder; no network calls")
        return []
    if not telegram.channels:
        logger.warning(
            "telegram source enabled but no public channels configured; "
            "placeholder makes no network calls"
        )
        return []
    raise TelegramError(
        "Telegram public-channel collection is a disabled architecture placeholder; "
        "no network calls are implemented until approved access and channel design exist"
    )
