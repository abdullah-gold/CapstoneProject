"""Pipeline entrypoint used by Makefile targets.

Implemented stages: ``ingest`` (Binance plus optional news/Reddit/X sources),
``export-labels``, ``filter``, ``sentiment``, ``features``, Phase 4-5 ``train``,
``eval`` and ``report``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from .config import AppConfig, load_config, load_influencers, load_source_trust
from .evaluation.experiment import (
    ABLATION_VARIANTS,
    SUPPORTED_MODELS,
    ExperimentRunner,
    aggregate_metrics,
    summarize_metrics,
    write_ablation_results,
    write_run_results,
)
from .evaluation.intervals import (
    INTERVAL_AGGREGATE_CSV_FILENAME,
    INTERVAL_AGGREGATE_FILENAME,
    INTERVAL_METRICS_FILENAME,
    aggregate_interval_metrics,
)
from .evaluation.report import run_report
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
from .filtering.tuning import tune_hard_filter_thresholds, write_filter_tuning
from .ingest.binance import binance_symbol, ingest_binance
from .ingest.influencers import XCredentialsError, ingest_influencers
from .ingest.news import ingest_news
from .ingest.social import RedditCredentialsError, ingest_reddit
from .ingest.status import source_statuses
from .ingest.storage import read_raw_posts
from .ingest.telegram import TelegramError, ingest_telegram
from .sentiment.finbert import FinBertScorer
from .sentiment.pipeline import score_posts, write_scored_posts
from .utils.frequency import floor_to_frequency
from .utils.logging import configure_logging, get_logger, new_run_id
from .utils.time import parse_iso_utc, utc_now

STAGES = (
    "ingest",
    "export-labels",
    "tune-thresholds",
    "filter",
    "sentiment",
    "features",
    "train",
    "eval",
    "report",
)
SOURCES = ("binance", "news", "reddit", "influencer", "telegram")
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
    parser.add_argument(
        "--models",
        action="append",
        help=f"model(s) for train; may be repeated or comma-separated ({', '.join(SUPPORTED_MODELS)})",
    )
    parser.add_argument(
        "--settings",
        action="append",
        help="feature setting(s) for train; may be repeated or comma-separated (A, B, C)",
    )
    parser.add_argument("--seed", type=int, help="random seed / base neural seed (default: models.base_seed)")
    parser.add_argument("--run-id", help="run id for train/run selector for eval and report")
    parser.add_argument(
        "--ablations",
        action="store_true",
        help="also run CredSent-XGB ablation variants (requires setting C inputs)",
    )
    parser.add_argument(
        "--ablation-variants",
        action="append",
        help="ablation variant(s) for --ablations; repeatable or comma-separated",
    )
    parser.add_argument(
        "--intervals",
        action="store_true",
        help="also compute split-conformal prediction intervals and coverage metrics",
    )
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
    end = parse_iso_utc(args.end) if args.end else floor_to_frequency(utc_now(), config.data.frequency)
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

    trust_config = None
    influencer_config = None
    try:
        trust_config = load_source_trust(base_dir / config.trust_file)
    except (FileNotFoundError, ValueError) as exc:
        logger.warning("source trust file not available: %s", exc)
    try:
        influencer_config = load_influencers(base_dir / config.influencers_file)
    except (FileNotFoundError, ValueError) as exc:
        logger.warning("influencer list file not available: %s", exc)

    errors: dict[str, str] = {}
    statuses = source_statuses(
        config,
        trust_config=trust_config,
        influencer_config=influencer_config,
        errors=errors,
    )
    for name in SOURCES:
        entry = statuses[name]
        print(f"source {name}: status={entry['status']} detail={entry['detail']}")

    if "binance" in selected:
        if config.sources.binance.enabled:
            try:
                summaries = ingest_binance(config, coins, start, end, base_dir, run_id=run_id)
                for summary in summaries:
                    print(
                        f"{summary.coin} ({summary.symbol}): fetched={summary.fetched} "
                        f"written={summary.written} skipped={summary.skipped}"
                    )
            except (RuntimeError, ValueError) as exc:
                logger.error("binance ingestion failed: %s", exc)
                errors["binance"] = str(exc)
                print(f"binance: error={exc}")
        else:
            logger.warning("binance source disabled in config.yaml; skipping")

    if "news" in selected:
        if not config.sources.news.enabled:
            logger.warning("news source disabled in config.yaml; skipping")
        elif trust_config is None:
            logger.error("news ingestion skipped: source trust file not available")
            errors["news"] = "source trust file not available"
            print("news: skipped (source trust file not available)")
        else:
            summaries = ingest_news(
                config,
                trust_config,
                start_utc=start,
                end_utc=end,
                base_dir=base_dir,
                run_id=run_id,
            )
            feed_errors: list[str] = []
            for summary in summaries:
                if summary.error:
                    feed_errors.append(f"{summary.feed}: {summary.error}")
                    print(f"news {summary.feed}: error={summary.error}")
                else:
                    print(
                        f"news {summary.feed}: fetched={summary.fetched} "
                        f"written={summary.written} skipped={summary.skipped}"
                    )
            if feed_errors and len(feed_errors) == len(summaries):
                errors["news"] = "; ".join(feed_errors)

    if "reddit" in selected:
        try:
            summaries = ingest_reddit(
                config,
                start_utc=start,
                end_utc=end,
                base_dir=base_dir,
                run_id=run_id,
            )
            reddit_errors: list[str] = []
            for summary in summaries:
                prefix = "reddit mock" if summary.mock else "reddit"
                if summary.error:
                    reddit_errors.append(f"r/{summary.subreddit}: {summary.error}")
                    print(f"{prefix} r/{summary.subreddit}: error={summary.error}")
                else:
                    print(
                        f"{prefix} r/{summary.subreddit}: fetched={summary.fetched} "
                        f"written={summary.written} skipped={summary.skipped}"
                    )
            if reddit_errors and len(reddit_errors) == len(summaries):
                errors["reddit"] = "; ".join(reddit_errors)
        except (RedditCredentialsError, RuntimeError, ValueError) as exc:
            logger.error("reddit ingestion skipped: %s", exc)
            print(f"reddit: skipped ({exc})")

    if "influencer" in selected:
        if influencer_config is None:
            logger.error("influencer ingestion skipped: influencer list file not available")
            errors["influencer"] = "influencer list file not available"
            print("influencer: skipped (influencer list file not available)")
        else:
            try:
                summaries = ingest_influencers(
                    config,
                    influencer_config,
                    start_utc=start,
                    end_utc=end,
                    base_dir=base_dir,
                    run_id=run_id,
                )
                x_errors: list[str] = []
                for summary in summaries:
                    if summary.error:
                        x_errors.append(f"@{summary.handle}: {summary.error}")
                        print(f"x @{summary.handle}: error={summary.error}")
                    else:
                        print(
                            f"x @{summary.handle}: fetched={summary.fetched} "
                            f"written={summary.written} skipped={summary.skipped}"
                        )
                if x_errors and len(x_errors) == len(summaries):
                    errors["influencer"] = "; ".join(x_errors)
            except (XCredentialsError, RuntimeError, ValueError) as exc:
                logger.error("influencer ingestion skipped: %s", exc)
                print(f"influencer: skipped ({exc})")

    if "telegram" in selected:
        try:
            summaries = ingest_telegram(
                config,
                start_utc=start,
                end_utc=end,
                base_dir=base_dir,
                run_id=run_id,
            )
            for summary in summaries:
                if summary.error:
                    print(f"telegram {summary.channel}: error={summary.error}")
                else:
                    print(
                        f"telegram {summary.channel}: fetched={summary.fetched} "
                        f"written={summary.written} skipped={summary.skipped}"
                    )
        except (TelegramError, RuntimeError, ValueError) as exc:
            logger.error("telegram ingestion skipped: %s", exc)
            print(f"telegram: skipped ({exc})")

    if errors:
        updated = source_statuses(
            config,
            trust_config=trust_config,
            influencer_config=influencer_config,
            errors=errors,
        )
        for name in errors:
            entry = updated[name]
            print(f"source {name}: status={entry['status']} detail={entry['detail']}")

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


def _run_tune_thresholds(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    posts = read_raw_posts(base_dir / config.data.raw_dir)
    if not posts:
        raise RuntimeError("no raw posts found; run the ingest stage first")
    raw_frame = raw_posts_frame(posts)
    labels_path = _resolve_path(base_dir, args.labels, f"{config.data.labels_dir}/{BOT_LABELS_FILENAME}")
    labels = load_bot_labels(labels_path)
    result = tune_hard_filter_thresholds(raw_frame, labels, config.filtering)
    output = base_dir / config.data.results_dir / "filter_tuning.json"
    write_filter_tuning(result, output)
    print(f"selected thresholds: {result['selected']}")
    print(f"configured thresholds: {result['configured']}")
    print(f"selected metrics: {result['metrics']}")
    print(f"theta kept unchanged at {result['theta']['value']}: {result['theta']['reason']}")
    print(f"wrote {output}")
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
    tuning = metrics.get("threshold_tuning", {})
    if tuning.get("tuned"):
        print(f"tuned thresholds: {tuning['selected']} (configured {tuning['configured']})")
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


def _flatten_options(values: list[str] | None, name: str) -> list[str]:
    if not values:
        return []
    result: list[str] = []
    for value in values:
        for item in value.split(","):
            stripped = item.strip()
            if stripped:
                result.append(stripped)
    if not result:
        raise ValueError(f"--{name} must not be empty")
    return list(dict.fromkeys(result))


def _run_train(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    if args.intervals:
        config = config.model_copy(
            update={"intervals": config.intervals.model_copy(update={"enabled": True})}
        )
    coins = _selected_coins(config, args.coin)
    models = _flatten_options(args.models, "models") or list(SUPPORTED_MODELS)
    settings = _flatten_options(args.settings, "settings") or ["A", "B", "C"]
    seed = config.models.base_seed if args.seed is None else int(args.seed)
    run_id = args.run_id or new_run_id("phase5")
    logger = get_logger("cryptoverse.cli.train", run_id=run_id)
    logger.info(
        "running walk-forward experiments for coins=%s models=%s settings=%s seed=%s",
        ",".join(coins),
        ",".join(models),
        ",".join(settings),
        seed,
    )
    runner = ExperimentRunner(
        config,
        base_dir,
        run_id=run_id,
        model_export_dir=base_dir / config.data.results_dir / run_id / "models",
    )
    results, skipped = runner.run_matrix(
        models=models,
        settings=settings,
        coins=coins,
        seed=seed,
    )
    run_dir = write_run_results(
        results,
        run_id=run_id,
        config=config,
        base_dir=base_dir,
        skipped=skipped,
        models=models,
        settings=settings,
        coins=coins,
        seed=seed,
    )
    print(f"run_id={run_id}")
    for item in skipped:
        print(
            f"SKIPPED {item['coin']} model={item['model']} setting={item['setting']}: {item['reason']}",
            file=sys.stderr,
        )
    summary = summarize_metrics(pd.concat([result.metrics for result in results], ignore_index=True))
    print(summary.to_string(index=False))
    print(f"wrote predictions, metrics, backtest and metadata to {run_dir}")
    if config.intervals.enabled:
        print(
            f"computed split-conformal intervals at target coverage "
            f"{config.intervals.coverage:g} on a {config.intervals.calibration_fraction:g} "
            "temporal calibration slice per training fold"
        )
    if args.ablations:
        variants = _flatten_options(args.ablation_variants, "ablation-variants") or list(
            ABLATION_VARIANTS
        )
        ablation_results, ablation_skipped = runner.run_ablations(
            coins=coins,
            seed=seed,
            variants=variants,
        )
        write_ablation_results(ablation_results, run_dir=run_dir, skipped=ablation_skipped)
        for item in ablation_skipped:
            print(
                f"SKIPPED ABLATION {item['coin']} model={item['model']} setting={item['setting']}: "
                f"{item['reason']}",
                file=sys.stderr,
            )
        if ablation_results:
            ablation_frame = summarize_metrics(
                pd.concat([result.metrics for result in ablation_results], ignore_index=True)
            )
            print(ablation_frame.to_string(index=False))
            print(f"wrote ablation metrics to {run_dir}")
    return 0


def _resolve_run_dir(config: AppConfig, base_dir: Path, run_id: str | None) -> Path:
    results_root = base_dir / config.data.results_dir
    if run_id:
        return results_root / run_id
    candidates = (
        sorted(
            (path for path in results_root.glob("*") if (path / "metrics.parquet").exists()),
            key=lambda path: path.name,
        )
        if results_root.exists()
        else []
    )
    if not candidates:
        raise FileNotFoundError(
            f"no saved run with metrics.parquet under {results_root}; run the train stage first"
        )
    return candidates[-1]


def _run_eval(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    run_dir = _resolve_run_dir(config, base_dir, args.run_id)
    metrics_path = run_dir / "metrics.parquet"
    if not metrics_path.exists():
        raise FileNotFoundError(f"metrics not found: {metrics_path}; run the train stage first")
    metric_frame = pd.read_parquet(metrics_path)
    summary = summarize_metrics(metric_frame)
    output_path = run_dir / "evaluation_summary.parquet"
    summary.to_parquet(output_path, index=False)
    summary.to_csv(run_dir / "evaluation_summary.csv", index=False)
    aggregate = aggregate_metrics(metric_frame)
    aggregate.to_parquet(run_dir / "evaluation_aggregate.parquet", index=False)
    aggregate.to_csv(run_dir / "evaluation_aggregate.csv", index=False)
    print(f"run_id={run_dir.name}")
    print(summary.to_string(index=False))
    print(f"wrote evaluation summary to {output_path}")
    print(f"wrote seed mean/std aggregate to {run_dir / 'evaluation_aggregate.parquet'}")
    interval_metrics_path = run_dir / INTERVAL_METRICS_FILENAME
    if interval_metrics_path.exists():
        interval_summary = aggregate_interval_metrics(pd.read_parquet(interval_metrics_path))
        interval_summary.to_parquet(run_dir / INTERVAL_AGGREGATE_FILENAME, index=False)
        interval_summary.to_csv(run_dir / INTERVAL_AGGREGATE_CSV_FILENAME, index=False)
        print(f"wrote interval aggregate to {run_dir / INTERVAL_AGGREGATE_FILENAME}")
    return 0


def _run_report(config: AppConfig, base_dir: Path, args: argparse.Namespace) -> int:
    run_dir = _resolve_run_dir(config, base_dir, args.run_id)
    report_path = run_report(run_dir)
    print(f"run_id={run_dir.name}")
    print(f"wrote report to {report_path}")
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
    if args.stage == "tune-thresholds":
        return _run_tune_thresholds(config, base_dir, args)
    if args.stage == "filter":
        return _run_filter(config, base_dir, args)
    if args.stage == "sentiment":
        return _run_sentiment(config, base_dir, args)
    if args.stage == "features":
        return _run_features(config, base_dir, args)
    if args.stage == "train":
        return _run_train(config, base_dir, args)
    if args.stage == "eval":
        return _run_eval(config, base_dir, args)
    if args.stage == "report":
        return _run_report(config, base_dir, args)

    print(f"stage '{args.stage}' is not implemented yet (later phase)", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
