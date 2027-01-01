"""Append-only raw file storage for Binance klines and post records.

Klines: <raw_dir>/binance/<coin>/<YYYY-MM-DD>.jsonl where the day is the UTC
open date of each kline. Raw kline arrays are stored untouched inside a small
wrapper that carries source, symbol, interval and collection time.

Posts: <raw_dir>/<source_type>/<YYYY-MM-DD>.jsonl where the day is the UTC
publish day. Each line is a validated RawPost JSON object; IDs already in a
day's file are skipped so reruns are idempotent.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..schemas import RawPost
from ..utils.time import format_utc

SOURCE = "binance"


@dataclass(frozen=True)
class AppendResult:
    written: int
    skipped: int
    files: tuple[Path, ...]


def _day_key(open_time_ms: int) -> str:
    return datetime.fromtimestamp(open_time_ms / 1000, tz=UTC).strftime("%Y-%m-%d")


def _validate_kline(kline: Sequence[object]) -> list[object]:
    if not isinstance(kline, (list, tuple)) or len(kline) < 7:
        raise ValueError("binance kline must be a sequence with at least 7 fields")
    record = list(kline)
    try:
        int(record[0])
    except (TypeError, ValueError) as exc:
        raise ValueError("kline open time must be an integer millisecond timestamp") from exc
    return record


def kline_path(raw_dir: Path, coin: str, open_time_ms: int) -> Path:
    return Path(raw_dir) / SOURCE / coin / f"{_day_key(open_time_ms)}.jsonl"


def _existing_open_times(path: Path, symbol: str, interval: str) -> set[int]:
    if not path.exists():
        return set()
    seen: set[int] = set()
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON in {path} line {line_no}") from exc
            if record.get("symbol") != symbol or record.get("interval") != interval:
                continue
            kline = record.get("kline")
            if isinstance(kline, list) and kline:
                seen.add(int(kline[0]))
    return seen


def append_raw_klines(
    raw_dir: Path,
    coin: str,
    symbol: str,
    interval: str,
    klines: Sequence[Sequence[object]],
    collected_at: datetime,
) -> AppendResult:
    """Append unseen klines for one coin to daily JSONL files.

    Existing files are never rewritten; duplicate (symbol, interval, open_time)
    records are skipped so rerunning ingestion is idempotent.
    """
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise ValueError("collected_at must be timezone-aware UTC")
    collected = format_utc(collected_at)

    by_day: dict[str, list[list[object]]] = defaultdict(list)
    for raw in klines:
        record = _validate_kline(raw)
        by_day[_day_key(int(record[0]))].append(record)

    written = 0
    skipped = 0
    files: list[Path] = []
    for day in sorted(by_day):
        path = Path(raw_dir) / SOURCE / coin / f"{day}.jsonl"
        existing = _existing_open_times(path, symbol, interval)
        new_records: list[list[object]] = []
        for record in by_day[day]:
            open_time = int(record[0])
            if open_time in existing:
                skipped += 1
                continue
            existing.add(open_time)
            new_records.append(record)
        if not new_records:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            for record in new_records:
                wrapper = {
                    "source": SOURCE,
                    "symbol": symbol,
                    "interval": interval,
                    "collected_at_utc": collected,
                    "kline": record,
                }
                handle.write(json.dumps(wrapper, ensure_ascii=False, separators=(",", ":")) + "\n")
        written += len(new_records)
        files.append(path)
    return AppendResult(written=written, skipped=skipped, files=tuple(files))


def _existing_post_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    seen: set[str] = set()
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON in {path} line {line_no}") from exc
            post_id = record.get("post_id") if isinstance(record, dict) else None
            if isinstance(post_id, str):
                seen.add(post_id)
    return seen


def append_raw_posts(raw_dir: Path, posts: Sequence[RawPost]) -> AppendResult:
    """Append unseen raw posts to JSONL files under ``raw_dir/<source_type>/``.

    Files are partitioned by UTC publish day. A post whose ``post_id`` already
    exists in that day's file is skipped, so reruns are idempotent and existing
    bytes are never rewritten.
    """
    by_path: dict[Path, list[RawPost]] = defaultdict(list)
    for post in posts:
        day = post.timestamp_utc.strftime("%Y-%m-%d")
        by_path[Path(raw_dir) / post.source_type / f"{day}.jsonl"].append(post)

    written = 0
    skipped = 0
    files: list[Path] = []
    for path in sorted(by_path):
        existing = _existing_post_ids(path)
        new_posts: list[RawPost] = []
        for post in by_path[path]:
            if post.post_id in existing:
                skipped += 1
                continue
            existing.add(post.post_id)
            new_posts.append(post)
        if not new_posts:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            for post in new_posts:
                payload = post.model_dump(mode="json")
                handle.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
        written += len(new_posts)
        files.append(path)
    return AppendResult(written=written, skipped=skipped, files=tuple(files))


def read_raw_posts(
    raw_dir: Path,
    *,
    source_types: Sequence[str] | None = None,
) -> list[RawPost]:
    """Read and validate raw posts, oldest publish day first."""
    allowed = tuple(source_types) if source_types is not None else ("news", "crowd", "influencer")
    posts: list[RawPost] = []
    for source_type in allowed:
        source_dir = Path(raw_dir) / source_type
        if not source_dir.exists():
            continue
        for path in sorted(source_dir.glob("*.jsonl")):
            with path.open("r", encoding="utf-8") as handle:
                for line_no, line in enumerate(handle, start=1):
                    text = line.strip()
                    if not text:
                        continue
                    try:
                        payload = json.loads(text)
                    except json.JSONDecodeError as exc:
                        raise ValueError(f"invalid JSON in {path} line {line_no}") from exc
                    try:
                        posts.append(RawPost.model_validate(payload))
                    except Exception as exc:
                        raise ValueError(f"invalid raw post in {path} line {line_no}: {exc}") from exc
    return sorted(posts, key=lambda post: (post.timestamp_utc, post.post_id))


def read_raw_kline_records(raw_dir: Path, coin: str) -> list[dict]:
    """Read all stored raw kline wrapper records for a coin, oldest day first."""
    coin_dir = Path(raw_dir) / SOURCE / coin
    if not coin_dir.exists():
        return []
    records: list[dict] = []
    for path in sorted(coin_dir.glob("*.jsonl")):
        with path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                text = line.strip()
                if not text:
                    continue
                try:
                    record = json.loads(text)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"invalid JSON in {path} line {line_no}") from exc
                if not isinstance(record, dict) or not isinstance(record.get("kline"), list):
                    raise ValueError(f"invalid raw kline record in {path} line {line_no}")
                records.append(record)
    return records
