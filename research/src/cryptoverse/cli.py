"""Pipeline entrypoint used by Makefile targets.

Implemented stages: ``ingest`` (Binance plus optional news/Reddit/X sources),
``export-labels``, ``filter``, ``sentiment`` and Phase 1 ``features`` (market
features). Later phases extend the remaining stages.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from .config import AppConfig, load_config, load_influencers, load_source_trust
from .features.build_table import (
    HOURLY_FEATURES_FILENAME,
    build_feature_table,
    merge_post_tables,
    write_hourly_features,
)
from .features.market_features import (
    MARKET_FEATURES_FILENAME,
    compute_market_features,
    load_bars_from_raw,
    write_market_features,
)
from .filtering.bot_model import write_bot_metrics
from .filtering.labelling import export_bot_label_sample, load_bot_labels
from .filtering.pipeline import filter_posts, raw_posts_frame, write_filtered_posts
from .ingest.binance import binance_symbol, ingest_binance
from .ingest.influencers import XCredentialsError, ingest_influencers
from .ingest.news import ingest_news
from .ingest.social import RedditCredentialsError, ingest_reddit
from .ingest.storage import read_raw_posts
from .sentiment.finbert import FinBertScorer
from .sentiment.pipeline import score_posts, write_scored_posts
from .utils.logging import configure_logging, get_logger, new_run_id
from .utils.time import floor_to_hour, parse_iso_utc, utc_now

STAGES = (
    "ingest",
    "export-labels",
    "filter",
    "sentiment",
    "features",
    "train",
    "eval",
    "report",
)
SOURCES = ("binance", "news", "reddit", "influencer")
FILTERED_POSTS_FILENAME = "filtered_posts.parquet"
SCORED_POSTS_FILENAME = "scored_posts.parquet"
BOT_LABELS_FILENAME = "bot_labels.csv"
BOT_METRICS_FILENAME = "bot_metrics.json"
BOT_LABEL_SAMPLE_FILENAME = "bot_label_sample.csv"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cryptoverse", description="CryptoVerse research pipeline")
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--config", default="config/config.yaml")
    parser.add_argument("--coin", action="append", help="coin filter; may be repeated")
    parser.add_argument("--start", help="UTC ISO start (inclusive), e.g. 2026-12-01T00:00:00Z")
    parser.add_argument("--end", help="UTC ISO end (exclusive), e.g. 2027-01-01T00:00:00Z")
    parser.add_argument(
        "--source",
        action="append",
        choices=SOURCES,
        help="source(s) for ingest; may be repeated (default: all enabled sources)",
    )
    parser.add_argument("--samples", type=int, default=1000, help="rows for export-labels")
    parser.add_argument("--export", help="output CSV path for export-labels")
    parser.add_argument("--labels", help="bot labels CSV path (default: data/labels/bot_labels.csv)")
    return parser


def _base_dir(config_path: str) -> Path:
    path = Path(config_path).resolve()
    # Standard layout: <research>/config/config.yaml -> <research>
    return path.parent.parent


def _resolve_path(base_dir: Path, value: str | None, default_relative: str) -> Path:
    path = Path(value) if value else Path(default_relative)
    if path.is_absolute():
        return path
    return base_dir / path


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
    selected = args.source or list(SOURCES)
    run_id = new_run_id("ingest")
    logger = get_logger("cryptoverse.cli.ingest", run_id=run_id)
    print(f"run_id={run_id}")

    if "binance" in selected:
        if config.sources.binance.enabled:
            summaries = ingest_binance(config, coins, start, end, base_dir, run_id=run_id)
            for summary in summaries:
                print(
                    f"{summary.coin} ({summary.symbol}): fetched={summary.fetched} "
                    f"written={summary.written} skipped={summary.skipped}"
                )
        else:
            logger.warning("binance source disabled in config.yaml; skipping")

    if "news" in selected:
        trust_config = load_source_trust(base_dir / config.trust_file)
        summaries = ingest_news(
            config,
            trust_config,
            start_utc=start,
            end_utc=end,
            base_dir=base_dir,
            run_id=run_id,
        )
        for summary in summaries:
            if summary.error:
                print(f"news {summary.feed}: error={summary.error}")
            else:
                print(
                    f"news {summary.feed}: fetched={summary.fetched} "
                    f"written={summary.written} skipped={summary.skipped}"
                )

    if "reddit" in selected:
        try:
            summaries = ingest_reddit(
                config,
                start_utc=start,
                end_utc=end,
                base_dir=base_dir,
                run_id=run_id,
            )
            for summary in summaries:
                if summary.error:
                    print(f"reddit r/{summary.subreddit}: error={summary.error}")
                else:
                    print(
                        f"reddit r/{summary.subreddit}: fetched={summary.fetched} "
                        f"written={summary.written} skipped={summary.skipped}"
                    )
        except RedditCredentialsError as exc:
            logger.error("reddit ingestion skipped: %s", exc)
            print(f"reddit: skipped ({exc})")

    if "influencer" in selected:
        influencer_config = load_influencers(base_dir / config.influencers_file)
        try:
            summaries = ingest_influencers(
                config,
                influencer_config,
                start_utc=start,
                end_utc=end,
                base_dir=base_dir,
                run_id=run_id,
            )
            for summary in summaries:
                if summary.error:
                    print(f"x @{summary.handle}: error={summary.error}")
                else:
                    print(
                        f"x @{summary.handle}: fetched={summary.fetched} "
                        f"written={summary.written} skipped={summary.skipped}"
                    )
        except XCredentialsError as exc:
            logger.error("influencer ingestion skipped: %s", exc)
            print(f"influencer: skipped ({exc})")

    return 0


def _run_export_labels(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    posts = read_raw_posts(base_dir / config.data.raw_dir)
    frame = raw_posts_frame(posts)
    if frame.empty:
        raise RuntimeError("no raw posts found; run the ingest stage first")
    output = _resolve_path(base_dir, args.export, f"{config.data.labels_dir}/{BOT_LABEL_SAMPLE_FILENAME}")
    exported = export_bot_label_sample(
        frame,
        output,
        sample_size=args.samples,
        seed=config.models.base_seed,
    )
    print(f"wrote {len(exported)} rows for labelling to {output}")
    return 0


def _run_filter(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    posts = read_raw_posts(base_dir / config.data.raw_dir)
    if not posts:
        raise RuntimeError("no raw posts found; run the ingest stage first")
    raw_frame = raw_posts_frame(posts)
    labels_path = _resolve_path(base_dir, args.labels, f"{config.data.labels_dir}/{BOT_LABELS_FILENAME}")
    labels = load_bot_labels(labels_path)
    run_id = new_run_id("filter")
    logger = get_logger("cryptoverse.cli.filter", run_id=run_id)
    logger.info("filtering %d raw posts using labels %s", len(raw_frame), labels_path)
    filtered, model, metrics = filter_posts(raw_frame, config, labels)

    output = base_dir / config.data.processed_dir / FILTERED_POSTS_FILENAME
    write_filtered_posts(filtered, output)
    metrics_path = base_dir / config.data.results_dir / BOT_METRICS_FILENAME
    write_bot_metrics(metrics, metrics_path)
    print(f"run_id={run_id}")
    print(f"wrote {len(filtered)} rows to {output}")
    print(f"bot model selected={model.selected} metrics written to {metrics_path}")
    print(f"bot metrics: logistic={model.metrics['logistic_regression']}")
    print(f"bot metrics: random_forest={model.metrics['random_forest']}")
    print(f"filter summary: {metrics['filter_summary']}")
    return 0


def _run_sentiment(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    posts = read_raw_posts(base_dir / config.data.raw_dir)
    if not posts:
        raise RuntimeError("no raw posts found; run the ingest stage first")
    raw_frame = raw_posts_frame(posts)
    filtered_path = base_dir / config.data.processed_dir / FILTERED_POSTS_FILENAME
    if not filtered_path.exists():
        raise FileNotFoundError(f"filtered posts not found: {filtered_path}; run the filter stage first")
    filtered = pd.read_parquet(filtered_path)
    trust_config = load_source_trust(base_dir / config.trust_file)
    cache_path = base_dir / config.data.interim_dir / "finbert_cache.parquet"
    scorer = FinBertScorer(
        config.sentiment.model_name,
        batch_size=config.sentiment.batch_size,
        cache_path=cache_path,
    )
    run_id = new_run_id("sentiment")
    logger = get_logger("cryptoverse.cli.sentiment", run_id=run_id)
    logger.info("scoring %d posts with %s", len(raw_frame), config.sentiment.model_name)
    scored = score_posts(raw_frame, filtered, trust_config, scorer)
    output = base_dir / config.data.processed_dir / SCORED_POSTS_FILENAME
    write_scored_posts(scored, output)
    print(f"run_id={run_id}")
    print(f"wrote {len(scored)} rows to {output}")
    return 0


def _run_features(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    coins = _selected_coins(config, args.coin)
    raw_dir = base_dir / config.data.raw_dir
    run_id = new_run_id("features")
    logger = get_logger("cryptoverse.features", run_id=run_id)
    logger.info("building market features for %s", ",".join(coins))
    frames: list[pd.DataFrame] = []
    market_by_coin: dict[str, pd.DataFrame] = {}
    bars_by_coin: dict[str, pd.DataFrame] = {}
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
        market_by_coin[coin] = features
        bars_by_coin[coin] = bars
        start = features["timestamp_utc"].min()
        end = features["timestamp_utc"].max()
        print(f"{coin}: bars={len(bars)} feature_rows={len(features)} range={start} .. {end}")
    if not frames:
        raise RuntimeError("no raw bars found for the selected coins; run ingest first")
    combined = pd.concat(frames, ignore_index=True).sort_values(["coin", "timestamp_utc"]).reset_index(drop=True)
    output_path = base_dir / config.data.processed_dir / MARKET_FEATURES_FILENAME
    write_market_features(combined, output_path)
    print(f"wrote {len(combined)} rows to {output_path}")

    filtered_path = base_dir / config.data.processed_dir / FILTERED_POSTS_FILENAME
    scored_path = base_dir / config.data.processed_dir / SCORED_POSTS_FILENAME
    raw_posts = read_raw_posts(raw_dir)
    if not raw_posts or not filtered_path.exists() or not scored_path.exists():
        logger.warning(
            "skipping hourly_features.parquet: raw posts, %s and %s are required (run filter and sentiment first)",
            filtered_path.name,
            scored_path.name,
        )
        return 0
    raw_frame = raw_posts_frame(raw_posts)
    filtered = pd.read_parquet(filtered_path)
    scored = pd.read_parquet(scored_path)
    merged_posts = merge_post_tables(raw_frame, filtered, scored)
    logger.warning(
        "building a full-range preview hourly_features.parquet; walk-forward evaluation must call "
        "build_feature_table per fold so regime cut-offs and beta use the training fold only"
    )
    hourly_frames: list[pd.DataFrame] = []
    for coin in coins:
        if coin not in market_by_coin:
            continue
        table = build_feature_table(
            coin,
            "C",
            None,
            market_features=market_by_coin[coin],
            scored_posts=merged_posts,
            config=config,
            prices=bars_by_coin[coin],
        )
        hourly_frames.append(table)
        print(f"{coin}: hourly_rows={len(table)}")
    hourly = (
        pd.concat(hourly_frames, ignore_index=True)
        .sort_values(["coin", "timestamp_utc"])
        .reset_index(drop=True)
    )
    hourly_path = base_dir / config.data.processed_dir / HOURLY_FEATURES_FILENAME
    write_hourly_features(hourly, hourly_path)
    print(f"wrote {len(hourly)} rows to {hourly_path}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging()
    config = load_config(args.config)
    base_dir = _base_dir(args.config)
    load_dotenv(base_dir / ".env", override=False)

    if args.stage == "ingest":
        return _run_ingest(config, base_dir, args)
    if args.stage == "export-labels":
        return _run_export_labels(config, base_dir, args)
    if args.stage == "filter":
        return _run_filter(config, base_dir, args)
    if args.stage == "sentiment":
        return _run_sentiment(config, base_dir, args)
    if args.stage == "features":
        return _run_features(config, base_dir, args)

    print(f"stage '{args.stage}' is not implemented yet (later phase)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
