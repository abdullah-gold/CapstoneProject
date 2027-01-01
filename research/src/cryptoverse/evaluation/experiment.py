"""Walk-forward Phase 4 experiment runner for baselines, XGBoost and SVR."""

from __future__ import annotations

import json
import logging
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..config import AppConfig, load_config, load_source_trust
from ..features.build_table import build_feature_table, merge_post_tables
from ..features.market_features import compute_market_features, load_bars_from_raw
from ..features.settings_abc import encode_setting_features, validate_setting
from ..filtering.labelling import load_bot_labels
from ..filtering.pipeline import filter_posts, raw_posts_frame
from ..ingest.binance import binance_symbol
from ..ingest.storage import read_raw_posts
from ..models.baselines import predict_arima, predict_naive
from ..models.ml import fit_predict_xgboost, fit_svr_model, predict_svr, split_train_validation
from ..schemas import Prediction
from ..sentiment.pipeline import score_posts
from ..utils.logging import new_run_id
from ..utils.seeds import set_seed
from ..utils.time import format_utc, utc_now
from .metrics import METRIC_COLUMNS, REGIME_SEGMENTS, metrics
from .walk_forward import Fold, walk_forward_folds

LOGGER = logging.getLogger(__name__)

SUPPORTED_MODELS = ("naive", "arima", "xgboost", "svr")
BASELINE_MODELS = frozenset({"naive", "arima"})
PREDICTION_COLUMNS = list(Prediction.model_fields)
SCORED_FILENAME = "scored_posts.parquet"
BOT_LABELS_FILENAME = "bot_labels.csv"
PREDICTIONS_FILENAME = "predictions.parquet"
METRICS_FILENAME = "metrics.parquet"
METADATA_FILENAME = "run_metadata.json"


@dataclass(frozen=True)
class RunResult:
    """Predictions and metrics for one model/setting/coin run."""

    run_id: str
    model: str
    setting: str
    coin: str
    seed: int
    predictions: pd.DataFrame
    metrics: pd.DataFrame
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FoldData:
    """Fold-specific feature rows with training and test target rows."""

    fold: Fold
    train: pd.DataFrame
    test: pd.DataFrame
    regime_by_timestamp: dict[pd.Timestamp, str]


class CachedScoreScorer:
    """Reuse stored post sentiment scores while fold-specific filtering is applied."""

    def __init__(self, scored: pd.DataFrame) -> None:
        required = {"post_id", "p_pos", "p_neu", "p_neg", "s", "c"}
        missing = required - set(scored.columns)
        if missing:
            raise ValueError(f"stored scored posts are missing columns: {sorted(missing)}")
        if scored["post_id"].duplicated().any():
            raise ValueError("stored scored posts contain duplicate post_id values")
        self._scores = scored.set_index(scored["post_id"].astype(str))[
            ["p_pos", "p_neu", "p_neg", "s", "c"]
        ]

    def score_texts(
        self,
        texts: list[str],
        *,
        post_ids: list[str] | None = None,
    ) -> pd.DataFrame:
        del texts
        if post_ids is None:
            raise ValueError("CachedScoreScorer requires post_ids")
        ids = [str(post_id) for post_id in post_ids]
        missing = [post_id for post_id in ids if post_id not in self._scores.index]
        if missing:
            raise ValueError(
                f"stored scored posts are missing {len(missing)} raw post ids, e.g. {missing[0]!r}; "
                "rerun the sentiment stage"
            )
        return self._scores.loc[ids].reset_index(drop=True)


def _empty_posts_frame() -> pd.DataFrame:
    columns = [
        "post_id",
        "timestamp_utc",
        "source_type",
        "coin",
        "author_id",
        "engagement",
        "engagement_collected_at_utc",
        "s",
        "kappa",
        "cluster_id",
        "cluster_size",
        "novelty",
        "bot_prob",
        "trust",
        "c",
    ]
    return pd.DataFrame(columns=columns)


def training_labels_for_fold(
    labels: pd.DataFrame,
    raw_posts: pd.DataFrame,
    train_end: pd.Timestamp,
    bar_delta: pd.Timedelta,
) -> pd.DataFrame:
    """Return labels whose posts were published inside the training window."""
    if "post_id" not in labels.columns or "post_id" not in raw_posts.columns:
        raise ValueError("labels and raw posts must contain post_id")
    if "timestamp_utc" not in raw_posts.columns:
        raise ValueError("raw posts must contain timestamp_utc")
    end = pd.Timestamp(train_end)
    if end.tzinfo is None:
        raise ValueError("train_end must be timezone-aware UTC")
    end = end.tz_convert("UTC")
    raw = raw_posts[["post_id", "timestamp_utc"]].copy()
    timestamps = pd.to_datetime(raw["timestamp_utc"], utc=True)
    # The training bar train_end covers [train_end, train_end + bar_delta), and
    # posts in that bar are available at its close, so labels up to its close
    # are inside the training window.
    eligible_ids = set(
        raw.loc[timestamps < end + bar_delta, "post_id"].astype(str)
    )
    selected = labels[labels["post_id"].astype(str).isin(eligible_ids)].copy()
    return selected.reset_index(drop=True)


def _git_state(base_dir: Path) -> tuple[str, bool | None]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=base_dir,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=base_dir,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        return commit, bool(status.strip())
    except Exception:
        return "unknown", None


class ExperimentRunner:
    """Run walk-forward experiments with fold-causal filtering and fitting."""

    def __init__(
        self,
        config: AppConfig,
        base_dir: Path,
        *,
        run_id: str | None = None,
    ) -> None:
        self.config = config
        self.base_dir = Path(base_dir)
        self.run_id = run_id or new_run_id("phase4")
        self.bar_delta = pd.Timedelta(config.data.frequency)
        raw_dir = self.base_dir / config.data.raw_dir
        posts = read_raw_posts(raw_dir)
        self.raw_frame = raw_posts_frame(posts) if posts else _empty_posts_frame()
        self.labels_path = self.base_dir / config.data.labels_dir / BOT_LABELS_FILENAME
        self.scored_path = self.base_dir / config.data.processed_dir / SCORED_FILENAME
        self.labels: pd.DataFrame | None = None
        self.stored_scored: pd.DataFrame | None = None
        self.sentiment_reason = self._sentiment_blocker()
        if self.sentiment_reason is None:
            self.labels = load_bot_labels(self.labels_path)
            self.stored_scored = pd.read_parquet(self.scored_path)
        self.trust = load_source_trust(self.base_dir / config.trust_file)

    def _sentiment_blocker(self) -> str | None:
        if self.raw_frame.empty:
            return "no raw posts found; Phase 2 ingestion is required for settings B/C"
        if not self.labels_path.exists():
            return f"bot labels not found: {self.labels_path}; settings B/C need fold-only bot model training"
        if not self.scored_path.exists():
            return f"scored posts not found: {self.scored_path}; run sentiment first"
        return None

    def _fold_posts(self, fold: Fold, seed: int) -> pd.DataFrame:
        if self.sentiment_reason is not None or self.labels is None or self.stored_scored is None:
            raise RuntimeError(self.sentiment_reason or "sentiment inputs unavailable")
        labels_train = training_labels_for_fold(
            self.labels,
            self.raw_frame,
            fold.train_end,
            self.bar_delta,
        )
        if labels_train.empty:
            raise RuntimeError(
                f"no labelled posts available in training fold ending {format_utc(fold.train_end.to_pydatetime())}"
            )
        filtered, _model, _metrics = filter_posts(
            self.raw_frame,
            self.config,
            labels_train,
            seed=seed,
        )
        scored = score_posts(
            self.raw_frame,
            filtered,
            self.trust,
            CachedScoreScorer(self.stored_scored),
        )
        return merge_post_tables(self.raw_frame, filtered, scored)

    def _load_bars(self, coin: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        symbol = binance_symbol(coin, self.config.sources.binance.quote_asset)
        raw_dir = self.base_dir / self.config.data.raw_dir
        bars = load_bars_from_raw(raw_dir, coin, symbol, self.config.data.frequency)
        if bars.empty:
            raise RuntimeError(
                f"no raw bars for {coin} ({symbol}); run ingest before Phase 4 evaluation"
            )
        market = compute_market_features(
            bars,
            coin=coin,
            freq=self.config.data.frequency,
            return_lags=self.config.features.return_lags_hours,
        )
        return bars, market

    def _prepare_coin_folds(
        self,
        coin: str,
        settings: Sequence[str],
        *,
        need_sentiment: bool,
        seed: int,
    ) -> list[FoldData]:
        bars, market = self._load_bars(coin)
        timestamps = pd.DatetimeIndex(pd.to_datetime(market["timestamp_utc"], utc=True))
        folds = list(walk_forward_folds(timestamps, self.config.walk_forward))
        if not folds:
            raise RuntimeError(
                f"not enough {coin} feature rows ({len(market)}) for the configured walk-forward folds"
            )
        representative = "C" if need_sentiment else (settings[0] if settings else "A")
        table_rows: list[FoldData] = []
        for fold in folds:
            posts = self._fold_posts(fold, seed) if need_sentiment else _empty_posts_frame()
            table = build_feature_table(
                coin,
                representative,
                fold,
                market_features=market,
                scored_posts=posts,
                config=self.config,
                prices=bars,
            )
            frame = table.copy()
            frame["_timestamp"] = pd.to_datetime(frame["timestamp_utc"], utc=True)
            train = frame[
                frame["_timestamp"].isin(fold.train_index)
                & frame["target_return"].notna()
                & frame["target_direction"].notna()
            ].copy()
            test = frame[
                frame["_timestamp"].isin(fold.test_index)
                & frame["target_return"].notna()
                & frame["target_direction"].notna()
            ].copy()
            if train.empty or test.empty:
                LOGGER.warning(
                    "%s fold %d skipped: no usable training or test target rows",
                    coin,
                    fold.index,
                )
                continue
            train = train.sort_values("_timestamp").reset_index(drop=True)
            test = test.sort_values("_timestamp").reset_index(drop=True)
            regime_by_timestamp = dict(zip(frame["_timestamp"], frame["regime"], strict=True))
            table_rows.append(
                FoldData(
                    fold=fold,
                    train=train,
                    test=test,
                    regime_by_timestamp=regime_by_timestamp,
                )
            )
        if not table_rows:
            raise RuntimeError(f"{coin} has no walk-forward folds with usable target rows")
        return table_rows

    def _predict_fold(
        self,
        model: str,
        setting: str,
        coin: str,
        seed: int,
        fold_data: FoldData,
    ) -> tuple[pd.DataFrame, dict[str, Any], list[str]]:
        del coin
        train_frame = fold_data.train
        test_frame = fold_data.test
        if model == "naive":
            forecast = predict_naive(train_frame, test_frame)
        elif model == "arima":
            forecast = predict_arima(
                train_frame,
                test_frame,
                freq=self.config.data.frequency,
            )
        else:
            fit_frame, val_frame = split_train_validation(
                train_frame,
                self.config.models.validation_fraction,
            )
            return_lags = self.config.features.return_lags_hours
            include_influencer = self.config.sources.influencer.enabled
            X_fit = encode_setting_features(
                fit_frame,
                setting,
                return_lags=return_lags,
                include_influencer=include_influencer,
            )
            X_val = encode_setting_features(
                val_frame,
                setting,
                return_lags=return_lags,
                include_influencer=include_influencer,
            )
            X_test = encode_setting_features(
                test_frame,
                setting,
                return_lags=return_lags,
                include_influencer=include_influencer,
            )
            y_fit = fit_frame["target_return"].to_numpy(dtype=float)
            y_val = val_frame["target_return"].to_numpy(dtype=float)
            d_fit = fit_frame["target_direction"].to_numpy(dtype=int)
            d_val = val_frame["target_direction"].to_numpy(dtype=int)
            if model == "xgboost":
                forecast = fit_predict_xgboost(
                    X_fit,
                    y_fit,
                    d_fit,
                    X_val,
                    y_val,
                    d_val,
                    X_test,
                    self.config.models.xgboost,
                    seed,
                )
            elif model == "svr":
                fit = fit_svr_model(
                    X_fit,
                    y_fit,
                    X_val,
                    y_val,
                    c_grid=list(self.config.models.svr_c_grid),
                    epsilon_grid=list(self.config.models.svr_epsilon_grid),
                )
                forecast = predict_svr(fit, X_test)
            else:
                raise ValueError(f"unsupported model: {model}")

        if len(forecast.y_hat_return) != len(test_frame) or len(forecast.p_up) != len(test_frame):
            raise RuntimeError(f"{model} returned the wrong prediction length")
        rows = pd.DataFrame(
            {
                "run_id": self.run_id,
                "model": model,
                "setting": setting,
                "coin": fold_data.train["coin"].iloc[0],
                "fold": int(fold_data.fold.index),
                "timestamp_utc": test_frame["_timestamp"].to_numpy(),
                "y_true_return": test_frame["target_return"].to_numpy(dtype=float),
                "y_hat_return": np.asarray(forecast.y_hat_return, dtype=float),
                "p_up": np.clip(np.asarray(forecast.p_up, dtype=float), 0.0, 1.0),
                "y_true_direction": test_frame["target_direction"].to_numpy(dtype=int),
                "seed": int(seed),
            }
        )
        regimes = [str(fold_data.regime_by_timestamp[timestamp]) for timestamp in test_frame["_timestamp"]]
        details = {"fold": int(fold_data.fold.index), **forecast.details}
        return rows, details, regimes

    def _execute(
        self,
        model: str,
        setting: str,
        coin: str,
        seed: int,
        fold_rows: list[FoldData],
    ) -> RunResult:
        if model not in SUPPORTED_MODELS:
            raise ValueError(f"unsupported model: {model}")
        validate_setting(setting)
        set_seed(seed)
        prediction_frames: list[pd.DataFrame] = []
        regimes: list[str] = []
        fold_details: list[dict[str, Any]] = []
        for fold_data in fold_rows:
            frame, details, fold_regimes = self._predict_fold(model, setting, coin, seed, fold_data)
            prediction_frames.append(frame)
            regimes.extend(fold_regimes)
            fold_details.append(details)
        predictions = pd.concat(prediction_frames, ignore_index=True)
        validated_rows = []
        for row in predictions.to_dict("records"):
            validated = Prediction.model_validate(row)
            validated_rows.append(validated.model_dump())
        predictions = pd.DataFrame(validated_rows, columns=PREDICTION_COLUMNS)
        metric_frame = metrics(
            predictions["y_true_return"],
            predictions["y_hat_return"],
            pd.Series(regimes),
        )
        metric_frame.insert(0, "run_id", self.run_id)
        metric_frame.insert(1, "model", model)
        metric_frame.insert(2, "setting", setting)
        metric_frame.insert(3, "coin", coin)
        metric_frame.insert(4, "seed", int(seed))
        metric_frame = metric_frame[["run_id", "model", "setting", "coin", "seed", *METRIC_COLUMNS]]
        return RunResult(
            run_id=self.run_id,
            model=model,
            setting=setting,
            coin=coin,
            seed=int(seed),
            predictions=predictions,
            metrics=metric_frame,
            details={"folds": fold_details},
        )

    def run_matrix(
        self,
        *,
        models: Sequence[str],
        settings: Sequence[str],
        coins: Sequence[str],
        seed: int,
    ) -> tuple[list[RunResult], list[dict[str, str]]]:
        """Run every applicable model/setting/coin combination."""
        model_list = list(dict.fromkeys(models))
        setting_list = list(dict.fromkeys(settings))
        coin_list = list(dict.fromkeys(coins))
        if not model_list or not setting_list or not coin_list:
            raise ValueError("models, settings and coins must not be empty")
        for model in model_list:
            if model not in SUPPORTED_MODELS:
                raise ValueError(f"unsupported model {model!r}; expected one of {SUPPORTED_MODELS}")
        for setting in setting_list:
            validate_setting(setting)

        results: list[RunResult] = []
        skipped: list[dict[str, str]] = []
        needs_sentiment = any(setting in {"B", "C"} for setting in setting_list)
        for coin in coin_list:
            available_settings = list(setting_list)
            if needs_sentiment and self.sentiment_reason is not None:
                reason = self.sentiment_reason
                available_settings = [setting for setting in setting_list if setting == "A"]
                selected_baselines = [model for model in model_list if model in BASELINE_MODELS]
                for model in model_list:
                    if model in BASELINE_MODELS:
                        # Baselines are setting-independent; record their B/C
                        # skips once with only the selected baseline names.
                        if selected_baselines and model == selected_baselines[0]:
                            for setting in setting_list:
                                if setting in {"B", "C"}:
                                    skipped.append(
                                        {
                                            "coin": coin,
                                            "model": ",".join(selected_baselines),
                                            "setting": setting,
                                            "reason": reason,
                                        }
                                    )
                        continue
                    for setting in setting_list:
                        if setting in {"B", "C"}:
                            skipped.append(
                                {
                                    "coin": coin,
                                    "model": model,
                                    "setting": setting,
                                    "reason": reason,
                                }
                            )
            if not available_settings:
                continue

            need_sentiment_for_coin = any(setting in {"B", "C"} for setting in available_settings)
            fold_rows = self._prepare_coin_folds(
                coin,
                available_settings,
                need_sentiment=need_sentiment_for_coin,
                seed=seed,
            )

            for model in model_list:
                if model in BASELINE_MODELS:
                    if "A" not in setting_list:
                        skipped.append(
                            {
                                "coin": coin,
                                "model": model,
                                "setting": ",".join(setting_list),
                                "reason": "setting-independent baselines are reported once under setting A",
                            }
                        )
                        continue
                    results.append(self._execute(model, "A", coin, seed, fold_rows))
                    continue
                for setting in available_settings:
                    results.append(self._execute(model, setting, coin, seed, fold_rows))
        if not results:
            reasons = "; ".join(
                f"{item['coin']}/{item['model']}/{item['setting']}: {item['reason']}" for item in skipped
            )
            raise RuntimeError(f"no Phase 4 experiments could run: {reasons or 'no combinations selected'}")
        return results, skipped


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def summarize_metrics(metric_frame: pd.DataFrame) -> pd.DataFrame:
    """Pivot long segment metrics into one row per model/setting/coin run."""
    required = {
        "run_id",
        "model",
        "setting",
        "coin",
        "seed",
        "segment",
        "n",
        "mae",
        "rmse",
        "smape",
        "directional_accuracy",
    }
    missing = required - set(metric_frame.columns)
    if missing:
        raise ValueError(f"metrics frame is missing columns: {sorted(missing)}")
    if metric_frame.empty:
        raise ValueError("metrics frame is empty")
    keys = ["run_id", "model", "setting", "coin", "seed"]
    value_columns = ["n", "mae", "rmse", "smape", "directional_accuracy"]
    overall = metric_frame[metric_frame["segment"] == "overall"].copy()
    if overall.duplicated(keys).any():
        raise ValueError("metrics frame has duplicate overall rows for one run")
    renamed_overall = overall[keys + value_columns].rename(
        columns={column: f"overall_{column}" for column in value_columns}
    )
    summary = renamed_overall
    for regime in REGIME_SEGMENTS:
        segment = metric_frame[metric_frame["segment"] == regime]
        label = regime.replace("-", "_")
        renamed = segment[keys + value_columns].rename(
            columns={column: f"{label}_{column}" for column in value_columns}
        )
        summary = summary.merge(renamed, on=keys, how="left", validate="one_to_one")
    summary = summary.sort_values(["coin", "setting", "model", "seed"]).reset_index(drop=True)
    ordered_columns = list(summary.columns)
    return summary[ordered_columns]


def write_run_results(
    results: Sequence[RunResult],
    *,
    run_id: str,
    config: AppConfig,
    base_dir: Path,
    skipped: Sequence[dict[str, str]],
    models: Sequence[str],
    settings: Sequence[str],
    coins: Sequence[str],
    seed: int,
    results_dir: Path | None = None,
) -> Path:
    """Write predictions, metrics and run metadata under results/<run_id>/."""
    if not results:
        raise ValueError("no results to write")
    output_root = results_dir if results_dir is not None else Path(base_dir) / config.data.results_dir
    run_dir = Path(output_root) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    predictions = pd.concat([result.predictions for result in results], ignore_index=True)
    metric_frame = pd.concat([result.metrics for result in results], ignore_index=True)
    predictions.to_parquet(run_dir / PREDICTIONS_FILENAME, index=False)
    metric_frame.to_parquet(run_dir / METRICS_FILENAME, index=False)

    git_hash, git_dirty = _git_state(Path(base_dir))
    metadata: dict[str, Any] = {
        "run_id": run_id,
        "created_at_utc": format_utc(utc_now()),
        "git_hash": git_hash,
        "git_dirty": git_dirty,
        "seed": int(seed),
        "models": list(models),
        "settings": list(settings),
        "coins": list(coins),
        "config_snapshot": config.model_dump(mode="json"),
        "skipped": list(skipped),
        "results": [
            {
                "model": result.model,
                "setting": result.setting,
                "coin": result.coin,
                "seed": result.seed,
                "n_predictions": int(len(result.predictions)),
                "folds": [detail.get("fold") for detail in result.details.get("folds", [])],
                "details": result.details,
            }
            for result in results
        ],
    }
    (run_dir / METADATA_FILENAME).write_text(
        json.dumps(_json_safe(metadata), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return run_dir


def run_experiment(
    model: str,
    setting: str,
    coin: str,
    seed: int,
    *,
    config: AppConfig | None = None,
    base_dir: Path | None = None,
    config_path: Path | str = "config/config.yaml",
    run_id: str | None = None,
) -> RunResult:
    """Run one model/setting/coin experiment over all walk-forward folds."""
    config_file = Path(config_path)
    if config is None:
        config = load_config(config_file)
    if base_dir is None:
        base_dir = config_file.resolve().parent.parent
    runner = ExperimentRunner(config, Path(base_dir), run_id=run_id)
    return runner.run_matrix(
        models=[model],
        settings=[setting],
        coins=[coin],
        seed=seed,
    )[0][0]
