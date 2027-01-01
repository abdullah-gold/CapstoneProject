"""Pipeline entrypoint used by Makefile targets.

Phase 1 implements ``ingest`` (Binance hourly OHLCV) and ``features`` (market
features). Later phases extend the remaining stages.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from .config import AppConfig, load_config
from .features.market_features import (
    MARKET_FEATURES_FILENAME,
    compute_market_features,
    load_bars_from_raw,
    write_market_features,
)
from .ingest.binance import binance_symbol, ingest_binance
from .utils.logging import configure_logging, get_logger, new_run_id
from .utils.time import floor_to_hour, parse_iso_utc, utc_now

STAGES = ("ingest", "filter", "sentiment", "features", "train", "eval", "report")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cryptoverse", description="CryptoVerse research pipeline")
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--config", default="config/config.yaml")
    parser.add_argument("--coin", action="append", help="coin filter; may be repeated")
    parser.add_argument("--start", help="UTC ISO start (inclusive), e.g. 2026-12-01T00:00:00Z")
    parser.add_argument("--end", help="UTC ISO end (exclusive), e.g. 2027-01-01T00:00:00Z")
    return parser


def _base_dir(config_path: str) -> Path:
    path = Path(config_path).resolve()
    # Standard layout: <research>/config/config.yaml -> <research>
    return path.parent.parent


def _selected_coins(config: AppConfig, requested: list[str] | None) -> list[str]:
    coins = requested or list(config.data.coins)
    unknown = [coin for coin in coins if coin not in config.data.coins]
    if unknown:
        raise ValueError(f"coins not configured in config.yaml: {unknown}")
    return coins


def _window(config: AppConfig, args: argparse.Namespace) -> tuple:
    end = parse_iso_utc(args.end) if args.end else floor_to_hour(utc_now())
    if args.start:
        start = parse_iso_utc(args.start)
    else:
        start = (pd.Timestamp(end) - pd.DateOffset(months=config.data.history_months)).to_pydatetime()
    if end <= start:
        raise ValueError("--end must be after --start")
    return start, end


def _run_ingest(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    start, end = _window(config, args)
    coins = _selected_coins(config, args.coin)
    run_id = new_run_id("ingest")
    summaries = ingest_binance(config, coins, start, end, base_dir, run_id=run_id)
    print(f"run_id={run_id}")
    for summary in summaries:
        print(
            f"{summary.coin} ({summary.symbol}): fetched={summary.fetched} "
            f"written={summary.written} skipped={summary.skipped}"
        )
    return 0


def _run_features(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    coins = _selected_coins(config, args.coin)
    raw_dir = base_dir / config.data.raw_dir
    run_id = new_run_id("features")
    logger = get_logger("cryptoverse.features", run_id=run_id)
    logger.info("building market features for %s", ",".join(coins))
    frames: list[pd.DataFrame] = []
    for coin in coins:
        symbol = binance_symbol(coin, config.sources.binance.quote_asset)
        bars = load_bars_from_raw(raw_dir, coin, symbol, config.data.frequency)
        if bars.empty:
            logger.warning("no raw bars for %s (%s); run the ingest stage first", coin, symbol)
            continue
        features = compute_market_features(
            bars,
            coin=coin,
            freq=config.data.frequency,
            return_lags=config.features.return_lags_hours,
        )
        frames.append(features)
        start = features["timestamp_utc"].min()
        end = features["timestamp_utc"].max()
        print(f"{coin}: bars={len(bars)} feature_rows={len(features)} range={start} .. {end}")
    if not frames:
        raise RuntimeError("no raw bars found for the selected coins; run ingest first")
    combined = pd.concat(frames, ignore_index=True).sort_values(["coin", "timestamp_utc"]).reset_index(drop=True)
    output_path = base_dir / config.data.processed_dir / MARKET_FEATURES_FILENAME
    write_market_features(combined, output_path)
    print(f"wrote {len(combined)} rows to {output_path}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging()
    config = load_config(args.config)
    base_dir = _base_dir(args.config)

    if args.stage == "ingest":
        return _run_ingest(config, base_dir, args)
    if args.stage == "features":
        return _run_features(config, base_dir, args)

    print(f"stage '{args.stage}' is not implemented yet (Phase 1 scaffold)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
