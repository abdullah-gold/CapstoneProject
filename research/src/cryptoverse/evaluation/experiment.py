"""Walk-forward experiment runner for Phase 4-5 models, ablation and backtests."""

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
from ..features.market_features import (
    compute_market_features,
    load_bars_from_raw,
    market_feature_columns,
)
from ..features.settings_abc import encode_setting_features, validate_setting
from ..filtering.labelling import load_bot_labels
from ..filtering.pipeline import filter_posts, raw_posts_frame
from ..ingest.binance import binance_symbol
from ..ingest.storage import read_raw_posts
from ..models.base import Forecast
from ..models.baselines import predict_arima, predict_naive
from ..models.credsent_xgb import fit_predict_credsent_xgb
from ..models.crsf_net import fit_predict_crsf_net
from ..models.dl import NEURAL_MODELS, build_sequence_windows, fit_predict_neural
from ..models.ml import fit_predict_xgboost, fit_svr_model, predict_svr, split_train_validation
from ..schemas import Prediction
from ..sentiment.pipeline import score_posts
from ..sentiment.stream_features import engagement_snapshot_diagnostics
from ..utils.logging import new_run_id
from ..utils.seeds import set_seed
from ..utils.time import format_utc, utc_now
from .ablation import (
    ABLATION_SPECS,
    ABLATION_VARIANTS,
    ablation_drop_columns,
    apply_post_ablation,
    variant_config_dict,
)
from .backtest import backtest, combine_backtests, select_threshold, simulate_positions
from .intervals import (
    INTERVAL_METRIC_COLUMNS,
    INTERVAL_METRICS_FILENAME,
    INTERVAL_PREDICTION_COLUMNS,
    INTERVAL_PREDICTIONS_FILENAME,
    conformal_interval_bounds,
    conformal_quantile,
    interval_metrics,
)
from .metrics import METRIC_COLUMNS, REGIME_SEGMENTS, metrics
from .walk_forward import Fold, walk_forward_folds

LOGGER = logging.getLogger(__name__)

SUPPORTED_MODELS = (
    "naive",
    "arima",
    "xgboost",
    "svr",
    "lstm",
    "gru",
    "transformer",
    "crsf_net",
    "credsent_xgb",
)
BASELINE_MODELS = frozenset({"naive", "arima"})
NEURAL_MODEL_SET = frozenset(NEURAL_MODELS)
MULTI_SEED_MODELS = frozenset((*NEURAL_MODELS, "crsf_net"))
PREDICTION_COLUMNS = list(Prediction.model_fields)
SCORED_FILENAME = "scored_posts.parquet"
BOT_LABELS_FILENAME = "bot_labels.csv"
PREDICTIONS_FILENAME = "predictions.parquet"
METRICS_FILENAME = "metrics.parquet"
BACKTEST_FILENAME = "backtest.parquet"
FEATURE_IMPORTANCE_FILENAME = "feature_importance.parquet"
SHAP_VALUES_FILENAME = "shap_values.parquet"
METADATA_FILENAME = "run_metadata.json"
ABLATION_METRICS_FILENAME = "ablation_metrics.parquet"
ABLATION_BACKTEST_FILENAME = "ablation_backtest.parquet"
ABLATION_FEATURE_IMPORTANCE_FILENAME = "ablation_feature_importance.parquet"
BACKTEST_COLUMNS = (
    "slippage",
    "fee",
    "threshold",
    "n_bars",
    "gross_return",
    "net_return",
    "sharpe",
    "max_drawdown",
    "win_rate",
    "trade_count",
    "buy_hold_return",
)
FEATURE_IMPORTANCE_COLUMNS = (
    "feature",
    "gain_importance",
    "shap_mean_abs",
)


@dataclass(frozen=True)
class RunResult:
    """Predictions and metrics for one model/setting/coin/seed run."""

    run_id: str
    model: str
    setting: str
    coin: str
    seed: int
    predictions: pd.DataFrame
    metrics: pd.DataFrame
    details: dict[str, Any] = field(default_factory=dict)
    backtest: pd.DataFrame | None = None
    feature_importance: pd.DataFrame | None = None
    shap_values: pd.DataFrame | None = None
    interval_predictions: pd.DataFrame | None = None
    interval_metrics: pd.DataFrame | None = None


@dataclass(frozen=True)
class FoldData:
    """Fold-specific feature rows with training/test targets and full context."""

    fold: Fold
    train: pd.DataFrame
    test: pd.DataFrame
    regime_by_timestamp: dict[pd.Timestamp, str]
    context: pd.DataFrame | None = None
    bot_stats: dict[str, Any] | None = None
    influencer_tuning: dict[str, Any] | None = None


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
        "platform",
        "subreddit",
        "followers",
        "karma",
        "following",
        "text",
        "account_created_utc",
        "collected_at_utc",
        "lang",
        "url_or_id",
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
    eligible_ids = set(raw.loc[timestamps < end + bar_delta, "post_id"].astype(str))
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
        model_export_dir: Path | None = None,
    ) -> None:
        self.config = config
        self.base_dir = Path(base_dir)
        self.run_id = run_id or new_run_id("phase5")
        self.model_export_dir = Path(model_export_dir) if model_export_dir is not None else None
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

    def _variant_config(self, variant: str | None) -> AppConfig:
        if variant == "no_influencer":
            influencer = self.config.sources.influencer.model_copy(update={"enabled": False})
            sources = self.config.sources.model_copy(update={"influencer": influencer})
            return self.config.model_copy(update={"sources": sources})
        return self.config

    def _fold_posts(
        self,
        fold: Fold,
        seed: int,
        variant: str | None = None,
        *,
        coin: str | None = None,
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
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
        filtered, model, bot_metrics = filter_posts(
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
        merged = merge_post_tables(self.raw_frame, filtered, scored)
        n_posts = int(len(filtered))
        if n_posts:
            kappa_zero = pd.to_numeric(filtered["kappa"]).astype(int) == 0
            bot_flagged = pd.to_numeric(filtered["bot_prob"]) >= 0.5
            duplicate = pd.to_numeric(filtered["cluster_size"]) > 1
            shares = {
                "hard_filtered": float(kappa_zero.mean()),
                "duplicate_posts": float(duplicate.mean()),
                "bot_flagged": float(bot_flagged.mean()),
                "removed_hard_or_bot": float((kappa_zero | bot_flagged).mean()),
                "zero_credibility_weight": float((pd.to_numeric(scored["w"]) == 0).mean()),
            }
        else:
            shares = {}
        diagnostic_frame = merged
        if coin is not None and "coin" in merged.columns:
            diagnostic_frame = merged[merged["coin"].astype(str) == str(coin)]
        engagement_diagnostics = engagement_snapshot_diagnostics(
            diagnostic_frame,
            freq=self.config.data.frequency,
        )
        merged = apply_post_ablation(merged, variant)
        stats = {
            "selected_bot_model": model.selected,
            "bot_metrics": model.metrics,
            "filter_summary": bot_metrics.get("filter_summary", {}),
            "threshold_tuning": bot_metrics.get("threshold_tuning", {}),
            "shares": shares,
            "engagement_snapshots": engagement_diagnostics,
            "ablation": variant_config_dict(variant),
        }
        return merged, stats

    def _load_bars(self, coin: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        symbol = binance_symbol(coin, self.config.sources.binance.quote_asset)
        raw_dir = self.base_dir / self.config.data.raw_dir
        bars = load_bars_from_raw(raw_dir, coin, symbol, self.config.data.frequency)
        if bars.empty:
            raise RuntimeError(
                f"no raw bars for {coin} ({symbol}); run ingest before evaluation"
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
        variant: str | None = None,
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
        feature_config = self._variant_config(variant)
        for fold in folds:
            posts, bot_stats = (
                self._fold_posts(fold, seed, variant, coin=coin)
                if need_sentiment
                else (_empty_posts_frame(), None)
            )
            table = build_feature_table(
                coin,
                representative,
                fold,
                market_features=market,
                scored_posts=posts,
                config=feature_config,
                prices=bars,
                keep_context_rows=True,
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
            context = frame.sort_values("_timestamp").reset_index(drop=True)
            table_rows.append(
                FoldData(
                    fold=fold,
                    train=train,
                    test=test,
                    regime_by_timestamp=regime_by_timestamp,
                    context=context,
                    bot_stats=bot_stats,
                    influencer_tuning=table.attrs.get("influencer_tuning"),
                )
            )
        if not table_rows:
            raise RuntimeError(f"{coin} has no walk-forward folds with usable target rows")
        return table_rows

    def _feature_include_influencer(self, variant: str | None) -> bool:
        if variant == "no_influencer":
            return False
        return bool(self.config.sources.influencer.enabled)

    def _encode_features(
        self,
        frame: pd.DataFrame,
        setting: str,
        variant: str | None = None,
    ) -> pd.DataFrame:
        encoded = encode_setting_features(
            frame,
            setting,
            return_lags=self.config.features.return_lags_hours,
            include_influencer=self._feature_include_influencer(variant),
        )
        drop_columns = ablation_drop_columns(variant)
        present = [column for column in drop_columns if column in encoded.columns]
        if present:
            encoded = encoded.drop(columns=present)
        if encoded.shape[1] == 0:
            raise ValueError("feature encoding produced no columns")
        return encoded.reset_index(drop=True)

    def _neural_sequences(
        self,
        fold_data: FoldData,
        frame: pd.DataFrame,
        setting: str,
        variant: str | None,
        *,
        require_all: bool,
    ) -> tuple[np.ndarray, pd.DataFrame]:
        if fold_data.context is None:
            raise RuntimeError("fold context rows are required for sequence models")
        context_features = self._encode_features(fold_data.context, setting, variant)
        context_timestamps = pd.DatetimeIndex(
            pd.to_datetime(fold_data.context["_timestamp"], utc=True)
        )
        target_timestamps = pd.DatetimeIndex(pd.to_datetime(frame["_timestamp"], utc=True))
        windows, valid = build_sequence_windows(
            context_features.to_numpy(dtype=float),
            context_timestamps,
            target_timestamps,
            int(self.config.features.sequence_length),
            freq=self.config.data.frequency,
        )
        if require_all and not bool(valid.all()):
            missing = int((~valid).sum())
            raise RuntimeError(
                f"not enough contiguous {self.config.features.sequence_length}-bar history "
                f"for {missing} test rows; check the market feature warm-up"
            )
        kept = frame.loc[valid].reset_index(drop=True)
        return windows[valid], kept

    def _crsf_sequences(
        self,
        fold_data: FoldData,
        frame: pd.DataFrame,
        variant: str | None,
        *,
        require_all: bool,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, pd.DataFrame]:
        """Build market/sentiment sequence windows plus per-sample regime codes."""
        if fold_data.context is None:
            raise RuntimeError("fold context rows are required for CRSF-Net")
        encoded = self._encode_features(fold_data.context, "C", variant)
        if "regime" not in encoded.columns:
            raise RuntimeError("CRSF-Net requires the setting-C regime column")
        market_columns = [
            column
            for column in market_feature_columns(self.config.features.return_lags_hours)
            if column in encoded.columns
        ]
        sentiment_columns = [
            column
            for column in encoded.columns
            if column not in market_columns and column != "regime"
        ]
        if not market_columns or not sentiment_columns:
            raise RuntimeError("CRSF-Net requires non-empty market and sentiment feature branches")
        context_timestamps = pd.DatetimeIndex(
            pd.to_datetime(fold_data.context["_timestamp"], utc=True)
        )
        target_timestamps = pd.DatetimeIndex(pd.to_datetime(frame["_timestamp"], utc=True))
        windows, valid = build_sequence_windows(
            encoded.to_numpy(dtype=float),
            context_timestamps,
            target_timestamps,
            int(self.config.features.sequence_length),
            freq=self.config.data.frequency,
        )
        if require_all and not bool(valid.all()):
            missing = int((~valid).sum())
            raise RuntimeError(
                f"not enough contiguous {self.config.features.sequence_length}-bar history "
                f"for {missing} CRSF-Net test rows; check the market feature warm-up"
            )
        kept = frame.loc[valid].reset_index(drop=True)
        selected = windows[valid]
        columns = list(encoded.columns)
        market_index = [columns.index(column) for column in market_columns]
        sentiment_index = [columns.index(column) for column in sentiment_columns]
        regime_index = columns.index("regime")
        market = selected[:, :, market_index]
        sentiment = selected[:, :, sentiment_index]
        regime_values = selected[:, -1, regime_index]
        if not np.isin(regime_values, [0.0, 1.0, 2.0]).all():
            raise RuntimeError("CRSF-Net regime codes must be 0, 1 or 2")
        return market, sentiment, regime_values.astype(int), kept

    def _save_model_artifact(
        self,
        forecast: Forecast,
        *,
        model: str,
        setting: str,
        coin: str,
        seed: int,
        fold_index: int,
        threshold: float,
        train_frame: pd.DataFrame,
    ) -> None:
        """Persist a fitted XGBoost model artifact for read-only API inference."""
        if self.model_export_dir is None or forecast.model_artifact is None:
            return
        artifact = forecast.model_artifact
        feature_names = artifact.get("feature_names") or forecast.feature_names
        regressor = artifact.get("regressor")
        if not feature_names or regressor is None:
            raise RuntimeError(f"incomplete model artifact for {model}/{setting}/{coin}")
        artifact_dir = (
            self.model_export_dir
            / f"{model}__{setting}__{coin}__seed{int(seed)}__fold{int(fold_index)}"
        )
        artifact_dir.mkdir(parents=True, exist_ok=True)
        regressor.get_booster().save_model(str(artifact_dir / "regressor.json"))
        classifier = artifact.get("classifier")
        classifier_file: str | None = None
        if classifier is not None:
            classifier_file = "classifier.json"
            classifier.get_booster().save_model(str(artifact_dir / classifier_file))
        trained_until: str | None = None
        if "_timestamp" in train_frame.columns and len(train_frame):
            latest = pd.to_datetime(train_frame["_timestamp"], utc=True).max()
            if pd.notna(latest):
                trained_until = format_utc(latest.to_pydatetime())
        manifest = {
            "artifact_format": "cryptoverse-xgboost-v1",
            "run_id": self.run_id,
            "model": model,
            "setting": setting,
            "coin": coin,
            "seed": int(seed),
            "fold": int(fold_index),
            "feature_names": [str(name) for name in feature_names],
            "threshold": float(threshold),
            "regressor_file": "regressor.json",
            "classifier_file": classifier_file,
            "base_rate": artifact.get("base_rate"),
            "trained_until_utc": trained_until,
            "created_at_utc": format_utc(utc_now()),
        }
        (artifact_dir / "manifest.json").write_text(
            json.dumps(_json_safe(manifest), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    def _predict_fold(
        self,
        model: str,
        setting: str,
        seed: int,
        fold_data: FoldData,
        variant: str | None = None,
    ) -> tuple[
        pd.DataFrame,
        dict[str, Any],
        list[str],
        dict[float, tuple[Any, np.ndarray]],
        pd.DataFrame | None,
        pd.DataFrame | None,
    ]:
        train_frame = fold_data.train
        test_frame = fold_data.test
        validation_p_up: np.ndarray | None = None
        val_returns: np.ndarray | None = None
        forecast_details: dict[str, Any]
        calibration_frame: pd.DataFrame | None = None
        calibration_targets: np.ndarray | None = None

        if self.config.intervals.enabled:
            model_train, calibration_frame = split_train_validation(
                train_frame,
                self.config.intervals.calibration_fraction,
            )
        else:
            model_train = train_frame
        fit_frame, val_frame = split_train_validation(
            model_train,
            self.config.models.validation_fraction,
        )

        if model in BASELINE_MODELS:
            if model == "naive":
                forecast = predict_naive(
                    model_train,
                    test_frame,
                    calibration_frame=calibration_frame,
                )
                validation_forecast = predict_naive(fit_frame, val_frame)
            else:
                forecast = predict_arima(
                    model_train,
                    test_frame,
                    freq=self.config.data.frequency,
                    calibration_frame=calibration_frame,
                )
                validation_forecast = predict_arima(
                    fit_frame,
                    val_frame,
                    freq=self.config.data.frequency,
                )
            validation_p_up = np.asarray(validation_forecast.p_up, dtype=float)
            val_returns = val_frame["target_return"].to_numpy(dtype=float)
            forecast_details = dict(forecast.details)
        elif model == "crsf_net":
            if setting != "C":
                raise ValueError("crsf_net must be run under setting C")
            X_market_fit, X_sentiment_fit, regime_fit, fit_used = self._crsf_sequences(
                fold_data, fit_frame, variant, require_all=False
            )
            if len(X_market_fit) < 2:
                raise RuntimeError("crsf_net has fewer than 2 training sequences with full history")
            X_market_val, X_sentiment_val, regime_val, val_used = self._crsf_sequences(
                fold_data, val_frame, variant, require_all=False
            )
            if len(X_market_val) < 1:
                raise RuntimeError("crsf_net has no validation sequences with full history")
            X_market_test, X_sentiment_test, regime_test, _ = self._crsf_sequences(
                fold_data, test_frame, variant, require_all=True
            )
            X_market_cal = None
            X_sentiment_cal = None
            regime_cal = None
            if calibration_frame is not None:
                X_market_cal, X_sentiment_cal, regime_cal, cal_used = self._crsf_sequences(
                    fold_data, calibration_frame, variant, require_all=False
                )
                if len(X_market_cal) < 1:
                    raise RuntimeError("crsf_net has no calibration sequences with full history")
                calibration_targets = cal_used["target_return"].to_numpy(dtype=float)
            forecast = fit_predict_crsf_net(
                X_market_fit,
                X_sentiment_fit,
                regime_fit,
                fit_used["target_return"].to_numpy(dtype=float),
                fit_used["target_direction"].to_numpy(dtype=int),
                X_market_val,
                X_sentiment_val,
                regime_val,
                val_used["target_return"].to_numpy(dtype=float),
                val_used["target_direction"].to_numpy(dtype=int),
                X_market_test,
                X_sentiment_test,
                regime_test,
                self.config.models.dl,
                seed,
                X_market_calibration=X_market_cal,
                X_sentiment_calibration=X_sentiment_cal,
                regime_calibration=regime_cal,
            )
            validation_p_up = forecast.validation_p_up
            val_returns = val_used["target_return"].to_numpy(dtype=float)
            forecast_details = dict(forecast.details)
        elif model in NEURAL_MODEL_SET:
            X_fit, fit_used = self._neural_sequences(
                fold_data, fit_frame, setting, variant, require_all=False
            )
            if len(X_fit) < 2:
                raise RuntimeError(f"{model} has fewer than 2 training sequences with full history")
            X_val, val_used = self._neural_sequences(
                fold_data, val_frame, setting, variant, require_all=False
            )
            if len(X_val) < 1:
                raise RuntimeError(f"{model} has no validation sequences with full history")
            X_test, _ = self._neural_sequences(
                fold_data, test_frame, setting, variant, require_all=True
            )
            X_calibration = None
            if calibration_frame is not None:
                X_calibration, cal_used = self._neural_sequences(
                    fold_data, calibration_frame, setting, variant, require_all=False
                )
                if len(X_calibration) < 1:
                    raise RuntimeError(f"{model} has no calibration sequences with full history")
                calibration_targets = cal_used["target_return"].to_numpy(dtype=float)
            forecast = fit_predict_neural(
                model,
                X_fit,
                fit_used["target_return"].to_numpy(dtype=float),
                fit_used["target_direction"].to_numpy(dtype=int),
                X_val,
                val_used["target_return"].to_numpy(dtype=float),
                val_used["target_direction"].to_numpy(dtype=int),
                X_test,
                self.config.models.dl,
                seed,
                X_calibration=X_calibration,
            )
            validation_p_up = forecast.validation_p_up
            val_returns = val_used["target_return"].to_numpy(dtype=float)
            forecast_details = dict(forecast.details)
        else:
            X_fit = self._encode_features(fit_frame, setting, variant)
            X_val = self._encode_features(val_frame, setting, variant)
            X_test = self._encode_features(test_frame, setting, variant)
            X_calibration = (
                self._encode_features(calibration_frame, setting, variant)
                if calibration_frame is not None
                else None
            )
            y_fit = fit_frame["target_return"].to_numpy(dtype=float)
            y_val = val_frame["target_return"].to_numpy(dtype=float)
            d_fit = fit_frame["target_direction"].to_numpy(dtype=int)
            d_val = val_frame["target_direction"].to_numpy(dtype=int)
            if model == "credsent_xgb":
                forecast = fit_predict_credsent_xgb(
                    X_fit,
                    y_fit,
                    d_fit,
                    X_val,
                    y_val,
                    d_val,
                    X_test,
                    self.config.models.xgboost,
                    seed,
                    setting=setting,
                    X_calibration=X_calibration,
                )
            elif model == "xgboost":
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
                    X_calibration=X_calibration,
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
                forecast = predict_svr(fit, X_test, X_calibration=X_calibration)
            else:
                raise ValueError(f"unsupported model: {model}")
            validation_p_up = forecast.validation_p_up
            val_returns = val_frame["target_return"].to_numpy(dtype=float)
            forecast_details = dict(forecast.details)

        if calibration_frame is not None and calibration_targets is None:
            calibration_targets = calibration_frame["target_return"].to_numpy(dtype=float)

        if len(forecast.y_hat_return) != len(test_frame) or len(forecast.p_up) != len(test_frame):
            raise RuntimeError(f"{model} returned the wrong prediction length")

        if self.config.backtest.threshold is not None:
            threshold = float(self.config.backtest.threshold)
        else:
            if validation_p_up is None or val_returns is None:
                raise RuntimeError(f"{model} did not provide validation predictions for threshold tuning")
            if len(validation_p_up) != len(val_returns):
                raise RuntimeError(f"{model} validation predictions and targets have different lengths")
            threshold = select_threshold(
                validation_p_up,
                val_returns,
                self.config.backtest.fee,
                self.config.backtest.default_slippage,
                self.config.backtest.threshold_grid,
            )

        if model in {"xgboost", "credsent_xgb"} and variant is None:
            self._save_model_artifact(
                forecast,
                model=model,
                setting=setting,
                coin=str(fold_data.train["coin"].iloc[0]),
                seed=seed,
                fold_index=int(fold_data.fold.index),
                threshold=float(threshold),
                train_frame=model_train,
            )

        p_up = np.clip(np.asarray(forecast.p_up, dtype=float), 0.0, 1.0)
        y_hat = np.asarray(forecast.y_hat_return, dtype=float)
        y_true = test_frame["target_return"].to_numpy(dtype=float)
        rows = pd.DataFrame(
            {
                "run_id": self.run_id,
                "model": model,
                "setting": setting,
                "coin": fold_data.train["coin"].iloc[0],
                "fold": int(fold_data.fold.index),
                "timestamp_utc": test_frame["_timestamp"].to_numpy(),
                "y_true_return": y_true,
                "y_hat_return": y_hat,
                "p_up": p_up,
                "y_true_direction": test_frame["target_direction"].to_numpy(dtype=int),
                "seed": int(seed),
            }
        )
        shap_frame: pd.DataFrame | None = None
        if (
            forecast.shap_values is not None
            and forecast.feature_names is not None
            and len(forecast.shap_values) == len(test_frame)
        ):
            shap_long = pd.DataFrame(
                forecast.shap_values,
                columns=list(forecast.feature_names),
            )
            shap_long.insert(0, "timestamp_utc", test_frame["_timestamp"].to_numpy())
            shap_long.insert(0, "fold", int(fold_data.fold.index))
            shap_long.insert(0, "seed", int(seed))
            shap_long.insert(0, "coin", fold_data.train["coin"].iloc[0])
            shap_long.insert(0, "setting", setting)
            shap_long.insert(0, "model", model)
            shap_frame = shap_long.melt(
                id_vars=["model", "setting", "coin", "seed", "fold", "timestamp_utc"],
                var_name="feature",
                value_name="shap_value",
            )
        regimes = [str(fold_data.regime_by_timestamp[timestamp]) for timestamp in test_frame["_timestamp"]]

        interval_frame: pd.DataFrame | None = None
        interval_details: dict[str, Any] | None = None
        if calibration_frame is not None:
            calibration_y_hat = forecast.calibration_y_hat_return
            if calibration_y_hat is None or calibration_targets is None:
                raise RuntimeError(f"{model} did not provide calibration forecasts for intervals")
            if len(calibration_y_hat) != len(calibration_targets):
                raise RuntimeError(f"{model} calibration forecast and target lengths differ")
            target_coverage = float(self.config.intervals.coverage)
            radius = conformal_quantile(calibration_targets - calibration_y_hat, target_coverage)
            lower, upper = conformal_interval_bounds(y_hat, radius)
            interval_frame = rows[
                [
                    "run_id",
                    "model",
                    "setting",
                    "coin",
                    "seed",
                    "fold",
                    "timestamp_utc",
                    "y_true_return",
                    "y_hat_return",
                ]
            ].copy()
            interval_frame["regime"] = regimes
            interval_frame["lower_return"] = lower
            interval_frame["upper_return"] = upper
            interval_frame["interval_width"] = upper - lower
            interval_frame["covered"] = (y_true >= lower) & (y_true <= upper)
            interval_frame["target_coverage"] = target_coverage
            interval_frame = interval_frame[list(INTERVAL_PREDICTION_COLUMNS)]
            interval_details = {
                "target_coverage": target_coverage,
                "calibration_fraction": float(self.config.intervals.calibration_fraction),
                "calibration_n": int(len(calibration_targets)),
                "radius": float(radius),
            }

        fee = float(self.config.backtest.fee)
        slippages = list(
            dict.fromkeys(
                [*self.config.backtest.slippage_grid, self.config.backtest.default_slippage]
            )
        )
        simulations: dict[float, tuple[Any, np.ndarray]] = {}
        backtest_details: dict[str, Any] = {}
        for slippage in slippages:
            slippage_value = float(slippage)
            result = backtest(
                p_up,
                y_true,
                fee,
                slippage_value,
                threshold,
                freq=self.config.data.frequency,
            )
            _, net_returns, _ = simulate_positions(p_up, y_true, fee, slippage_value, threshold)
            simulations[slippage_value] = (result, net_returns)
            backtest_details[f"{slippage_value:g}"] = result.as_dict()
        details = {
            "fold": int(fold_data.fold.index),
            **forecast_details,
            "threshold": float(threshold),
            "backtest": backtest_details,
        }
        if interval_details is not None:
            details["interval"] = interval_details
        if fold_data.bot_stats is not None:
            details["bot_stats"] = fold_data.bot_stats
        if fold_data.influencer_tuning is not None:
            details["influencer_tuning"] = fold_data.influencer_tuning
        return rows, details, regimes, simulations, shap_frame, interval_frame

    def _feature_importance_frame(
        self,
        model: str,
        setting: str,
        coin: str,
        seed: int,
        fold_details: list[dict[str, Any]],
    ) -> pd.DataFrame:
        gains: dict[str, list[float]] = {}
        shap_values: dict[str, list[float]] = {}
        for detail in fold_details:
            gain_map = detail.get("feature_importance_gain")
            if isinstance(gain_map, dict):
                for feature, value in gain_map.items():
                    gains.setdefault(str(feature), []).append(float(value))
            shap_map = detail.get("shap_mean_abs")
            if isinstance(shap_map, dict):
                for feature, value in shap_map.items():
                    shap_values.setdefault(str(feature), []).append(float(value))
        features = sorted(set(gains) | set(shap_values))
        rows = []
        for feature in features:
            gain_list = gains.get(feature, [])
            shap_list = shap_values.get(feature, [])
            rows.append(
                {
                    "run_id": self.run_id,
                    "model": model,
                    "setting": setting,
                    "coin": coin,
                    "seed": int(seed),
                    "feature": feature,
                    "gain_importance": float(np.mean(gain_list)) if gain_list else float("nan"),
                    "shap_mean_abs": float(np.mean(shap_list)) if shap_list else float("nan"),
                }
            )
        return pd.DataFrame(
            rows,
            columns=["run_id", "model", "setting", "coin", "seed", *FEATURE_IMPORTANCE_COLUMNS],
        )

    def _execute(
        self,
        model: str,
        setting: str,
        coin: str,
        seed: int,
        fold_rows: list[FoldData],
        *,
        variant: str | None = None,
        reported_model: str | None = None,
    ) -> RunResult:
        if model not in SUPPORTED_MODELS:
            raise ValueError(f"unsupported model: {model}")
        validate_setting(setting)
        if model in {"credsent_xgb", "crsf_net"} and setting != "C":
            raise ValueError(f"{model} must be run under setting C")
        set_seed(seed)
        model_label = reported_model or model
        prediction_frames: list[pd.DataFrame] = []
        regimes: list[str] = []
        fold_details: list[dict[str, Any]] = []
        fold_simulations: list[dict[float, tuple[Any, np.ndarray]]] = []
        shap_frames: list[pd.DataFrame] = []
        interval_frames: list[pd.DataFrame] = []
        for fold_data in fold_rows:
            frame, details, fold_regimes, simulations, shap_frame, interval_frame = self._predict_fold(
                model, setting, seed, fold_data, variant=variant
            )
            prediction_frames.append(frame)
            regimes.extend(fold_regimes)
            fold_details.append(details)
            fold_simulations.append(simulations)
            if shap_frame is not None and not shap_frame.empty:
                shap_frames.append(shap_frame)
            if interval_frame is not None and not interval_frame.empty:
                interval_frames.append(interval_frame)
        predictions = pd.concat(prediction_frames, ignore_index=True)
        predictions["model"] = model_label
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
        metric_frame.insert(1, "model", model_label)
        metric_frame.insert(2, "setting", setting)
        metric_frame.insert(3, "coin", coin)
        metric_frame.insert(4, "seed", int(seed))
        metric_frame = metric_frame[["run_id", "model", "setting", "coin", "seed", *METRIC_COLUMNS]]

        interval_predictions = None
        interval_metric_frame = None
        if interval_frames:
            interval_predictions = pd.concat(interval_frames, ignore_index=True)
            interval_predictions["model"] = model_label
            interval_predictions = interval_predictions[list(INTERVAL_PREDICTION_COLUMNS)]
            interval_metric_frame = interval_metrics(interval_predictions)
            interval_metric_frame.insert(0, "run_id", self.run_id)
            interval_metric_frame.insert(1, "model", model_label)
            interval_metric_frame.insert(2, "setting", setting)
            interval_metric_frame.insert(3, "coin", coin)
            interval_metric_frame.insert(4, "seed", int(seed))
            interval_metric_frame = interval_metric_frame[
                ["run_id", "model", "setting", "coin", "seed", *INTERVAL_METRIC_COLUMNS]
            ]

        slippages = list(fold_simulations[0].keys())
        fee = float(self.config.backtest.fee)
        backtest_rows: list[dict[str, Any]] = []
        for slippage in slippages:
            parts = [simulations[slippage] for simulations in fold_simulations]
            combined = combine_backtests(
                parts,
                fee=fee,
                slippage=float(slippage),
                freq=self.config.data.frequency,
            )
            row = {
                "run_id": self.run_id,
                "model": model_label,
                "setting": setting,
                "coin": coin,
                "seed": int(seed),
                **combined.as_dict(),
            }
            backtest_rows.append(row)
        backtest_frame = pd.DataFrame(backtest_rows)

        feature_importance = None
        if model in {"xgboost", "credsent_xgb"}:
            feature_graph = self._feature_importance_frame(
                model_label, setting, coin, seed, fold_details
            )
            if not feature_graph.empty:
                feature_importance = feature_graph
        shap_values = None
        if shap_frames:
            shap_values = pd.concat(shap_frames, ignore_index=True)
            shap_values.insert(0, "run_id", self.run_id)
            shap_values["model"] = model_label
            shap_values = shap_values[
                ["run_id", "model", "setting", "coin", "seed", "fold", "timestamp_utc", "feature", "shap_value"]
            ]
        return RunResult(
            run_id=self.run_id,
            model=model_label,
            setting=setting,
            coin=coin,
            seed=int(seed),
            predictions=predictions,
            metrics=metric_frame,
            details={"folds": fold_details},
            backtest=backtest_frame,
            feature_importance=feature_importance,
            shap_values=shap_values,
            interval_predictions=interval_predictions,
            interval_metrics=interval_metric_frame,
        )

    def _modes_for_model(
        self,
        model: str,
        setting_list: Sequence[str],
        available_settings: Sequence[str],
        skipped: list[dict[str, str]],
        coin: str,
    ) -> list[str]:
        if model in BASELINE_MODELS:
            return []
        if model in {"credsent_xgb", "crsf_net"}:
            if "C" not in setting_list:
                skipped.append(
                    {
                        "coin": coin,
                        "model": model,
                        "setting": ",".join(setting_list),
                        "reason": f"{model} requires setting C",
                    }
                )
                return []
            return [setting for setting in available_settings if setting == "C"]
        return [setting for setting in available_settings if setting in {"A", "B", "C"}]

    def run_matrix(
        self,
        *,
        models: Sequence[str],
        settings: Sequence[str],
        coins: Sequence[str],
        seed: int,
    ) -> tuple[list[RunResult], list[dict[str, str]]]:
        """Run every applicable model/setting/coin/seed combination."""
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
            runnable_settings: dict[str, list[str]] = {}
            for model in model_list:
                if model in BASELINE_MODELS:
                    if "A" in setting_list:
                        runnable_settings[model] = ["A"]
                    else:
                        skipped.append(
                            {
                                "coin": coin,
                                "model": model,
                                "setting": ",".join(setting_list),
                                "reason": "setting-independent baselines are reported once under setting A",
                            }
                        )
                else:
                    runnable_settings[model] = self._modes_for_model(
                        model, setting_list, available_settings, skipped, coin
                    )
            if not any(runnable_settings.values()):
                continue
            need_sentiment_for_coin = any(
                setting in {"B", "C"}
                for settings_for_model in runnable_settings.values()
                for setting in settings_for_model
            )
            fold_rows = self._prepare_coin_folds(
                coin,
                available_settings,
                need_sentiment=need_sentiment_for_coin,
                seed=seed,
            )
            for model in model_list:
                modes = runnable_settings.get(model, [])
                if not modes:
                    continue
                if model in BASELINE_MODELS:
                    results.append(self._execute(model, "A", coin, seed, fold_rows))
                    continue
                if model in MULTI_SEED_MODELS:
                    seeds = [seed + offset for offset in range(int(self.config.models.neural_seeds))]
                else:
                    seeds = [seed]
                for setting in modes:
                    for run_seed in seeds:
                        results.append(self._execute(model, setting, coin, run_seed, fold_rows))
        if not results:
            reasons = "; ".join(
                f"{item['coin']}/{item['model']}/{item['setting']}: {item['reason']}"
                for item in skipped
            )
            raise RuntimeError(f"no experiments could run: {reasons or 'no combinations selected'}")
        return results, skipped

    def run_ablations(
        self,
        *,
        coins: Sequence[str],
        seed: int,
        variants: Sequence[str] = ABLATION_VARIANTS,
    ) -> tuple[list[RunResult], list[dict[str, str]]]:
        """Run CredSent-XGB ablation variants (requires setting-C inputs)."""
        coin_list = list(dict.fromkeys(coins))
        variant_list = list(dict.fromkeys(variants))
        for variant in variant_list:
            if variant not in ABLATION_VARIANTS:
                raise ValueError(f"unknown ablation variant: {variant}")
        if not coin_list or not variant_list:
            raise ValueError("coins and ablation variants must not be empty")
        results: list[RunResult] = []
        skipped: list[dict[str, str]] = []
        if self.sentiment_reason is not None:
            for coin in coin_list:
                skipped.append(
                    {
                        "coin": coin,
                        "model": "credsent_xgb_ablation",
                        "setting": "C",
                        "reason": self.sentiment_reason,
                    }
                )
            return results, skipped
        for coin in coin_list:
            for variant in variant_list:
                fold_rows = self._prepare_coin_folds(
                    coin,
                    ["C"],
                    need_sentiment=True,
                    seed=seed,
                    variant=variant,
                )
                model_label = f"credsent_xgb_ablation_{variant}"
                results.append(
                    self._execute(
                        "credsent_xgb",
                        "C",
                        coin,
                        seed,
                        fold_rows,
                        variant=variant,
                        reported_model=model_label,
                    )
                )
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
    """Pivot long segment metrics into one row per model/setting/coin/seed run."""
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
    return summary


def aggregate_metrics(metric_frame: pd.DataFrame) -> pd.DataFrame:
    """Mean/std across seeds per model/setting/coin/segment."""
    required = {"model", "setting", "coin", "seed", "segment", "n", "mae", "rmse", "smape", "directional_accuracy"}
    missing = required - set(metric_frame.columns)
    if missing:
        raise ValueError(f"metrics frame is missing columns: {sorted(missing)}")
    if metric_frame.empty:
        raise ValueError("metrics frame is empty")
    rows: list[dict[str, Any]] = []
    group_columns = ["model", "setting", "coin", "segment"]
    for keys, group in metric_frame.groupby(group_columns, sort=True):
        record: dict[str, Any] = dict(zip(group_columns, keys, strict=True))
        record["n_seeds"] = int(group["seed"].nunique())
        for column in ("n", "mae", "rmse", "smape", "directional_accuracy"):
            values = pd.to_numeric(group[column], errors="coerce").to_numpy(dtype=float)
            record[f"{column}_mean"] = float(np.mean(values))
            record[f"{column}_std"] = (
                float(np.std(values, ddof=1)) if len(values) > 1 else 0.0
            )
        rows.append(record)
    aggregate = pd.DataFrame(rows)
    order = {"overall": 0, "bull": 1, "bear": 2, "high-vol": 3}
    aggregate["_segment_order"] = aggregate["segment"].map(order).fillna(99)
    aggregate = aggregate.sort_values(
        ["coin", "setting", "model", "_segment_order"]
    ).drop(columns="_segment_order")
    return aggregate.reset_index(drop=True)


def _engagement_limitations(results: Sequence[RunResult]) -> dict[str, Any]:
    """Aggregate unique per-coin/fold engagement fallback diagnostics."""
    seen: dict[tuple[str, int], dict[str, Any]] = {}
    for result in results:
        for detail in result.details.get("folds", []):
            stats = detail.get("bot_stats")
            if not isinstance(stats, dict):
                continue
            diagnostics = stats.get("engagement_snapshots")
            if not isinstance(diagnostics, dict):
                continue
            key = (str(result.coin), int(detail.get("fold", -1)))
            seen.setdefault(key, diagnostics)
    rule = (
        "engagement_factor=1 when the engagement snapshot is missing or "
        "collected after the bar close (prediction time)"
    )
    if not seen:
        return {
            "rule": rule,
            "evaluated": False,
            "n_coin_folds": 0,
            "total_post_rows_checked": 0,
            "fallback_to_one_total": 0,
            "fallback_share": 0.0,
            "folds": [],
        }
    folds: list[dict[str, Any]] = []
    total_posts = 0
    total_fallback = 0
    for (coin, fold), diagnostics in sorted(seen.items()):
        folds.append({"coin": coin, "fold": fold, **diagnostics})
        total_posts += int(diagnostics.get("n_posts", 0))
        total_fallback += int(diagnostics.get("fallback_to_one", 0))
    return {
        "rule": rule,
        "evaluated": True,
        "n_coin_folds": len(folds),
        "total_post_rows_checked": total_posts,
        "fallback_to_one_total": total_fallback,
        "fallback_share": float(total_fallback / total_posts) if total_posts else 0.0,
        "folds": folds,
    }


def _dedupe_fold_payloads(
    results: Sequence[RunResult],
    extract: Any,
) -> dict[str, Any]:
    seen: dict[tuple[str, int], dict[str, Any]] = {}
    for result in results:
        for detail in result.details.get("folds", []):
            payload = extract(detail)
            if not isinstance(payload, dict) or not payload:
                continue
            key = (str(result.coin), int(detail.get("fold", -1)))
            seen.setdefault(key, payload)
    folds = [
        {"coin": coin, "fold": fold, **payload}
        for (coin, fold), payload in sorted(seen.items())
    ]
    return {
        "evaluated": bool(folds),
        "n_coin_folds": len(folds),
        "folds": folds,
    }


def _threshold_tuning_provenance(results: Sequence[RunResult]) -> dict[str, Any]:
    return _dedupe_fold_payloads(
        results,
        lambda detail: (detail.get("bot_stats") or {}).get("threshold_tuning", {}),
    )


def _influencer_tuning_provenance(results: Sequence[RunResult]) -> dict[str, Any]:
    return _dedupe_fold_payloads(
        results,
        lambda detail: detail.get("influencer_tuning", {}),
    )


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
    """Write predictions, metrics, backtests, importances and metadata."""
    if not results:
        raise ValueError("no results to write")
    output_root = results_dir if results_dir is not None else Path(base_dir) / config.data.results_dir
    run_dir = Path(output_root) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    predictions = pd.concat([result.predictions for result in results], ignore_index=True)
    metric_frame = pd.concat([result.metrics for result in results], ignore_index=True)
    predictions.to_parquet(run_dir / PREDICTIONS_FILENAME, index=False)
    metric_frame.to_parquet(run_dir / METRICS_FILENAME, index=False)
    backtests = [result.backtest for result in results if result.backtest is not None and not result.backtest.empty]
    if backtests:
        pd.concat(backtests, ignore_index=True).to_parquet(
            run_dir / BACKTEST_FILENAME, index=False
        )
    feature_tables = [
        result.feature_importance
        for result in results
        if result.feature_importance is not None and not result.feature_importance.empty
    ]
    if feature_tables:
        pd.concat(feature_tables, ignore_index=True).to_parquet(
            run_dir / FEATURE_IMPORTANCE_FILENAME, index=False
        )
    shap_tables = [
        result.shap_values
        for result in results
        if result.shap_values is not None and not result.shap_values.empty
    ]
    if shap_tables:
        pd.concat(shap_tables, ignore_index=True).to_parquet(
            run_dir / SHAP_VALUES_FILENAME, index=False
        )
    interval_tables = [
        result.interval_predictions
        for result in results
        if result.interval_predictions is not None and not result.interval_predictions.empty
    ]
    if interval_tables:
        pd.concat(interval_tables, ignore_index=True).to_parquet(
            run_dir / INTERVAL_PREDICTIONS_FILENAME, index=False
        )
    interval_metric_tables = [
        result.interval_metrics
        for result in results
        if result.interval_metrics is not None and not result.interval_metrics.empty
    ]
    if interval_metric_tables:
        pd.concat(interval_metric_tables, ignore_index=True).to_parquet(
            run_dir / INTERVAL_METRICS_FILENAME, index=False
        )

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
        "asset_universe": {
            "coins": list(coins),
            "delisted_coins": list(config.data.delisted_coins),
            "note": (
                "Delisted assets are recorded here instead of being dropped to avoid "
                "survivorship bias; the shipped list is empty until supplied by the team."
            ),
        },
        "data_limitations": {
            "engagement_snapshots": _engagement_limitations(results),
            "influencer_stream_enabled": bool(config.sources.influencer.enabled),
        },
        "tuning": {
            "filter_thresholds": _threshold_tuning_provenance(results),
            "influencer": _influencer_tuning_provenance(results),
        },
        "intervals": {
            "enabled": bool(config.intervals.enabled),
            "method": "split_conformal_abs_residual" if config.intervals.enabled else None,
            "target_coverage": float(config.intervals.coverage),
            "calibration_fraction": float(config.intervals.calibration_fraction),
            "n_predictions": (
                int(sum(len(table) for table in interval_tables))
                if interval_tables
                else 0
            ),
        },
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


def write_ablation_results(
    results: Sequence[RunResult],
    *,
    run_dir: Path,
    skipped: Sequence[dict[str, str]] = (),
) -> None:
    """Write ablation metrics/backtests and append them to run metadata."""
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = run_dir / METADATA_FILENAME
    metadata: dict[str, Any] = {}
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if results:
        metric_frame = pd.concat([result.metrics for result in results], ignore_index=True)
        metric_frame.to_parquet(run_dir / ABLATION_METRICS_FILENAME, index=False)
        backtests = [
            result.backtest
            for result in results
            if result.backtest is not None and not result.backtest.empty
        ]
        if backtests:
            pd.concat(backtests, ignore_index=True).to_parquet(
                run_dir / ABLATION_BACKTEST_FILENAME, index=False
            )
        feature_tables = [
            result.feature_importance
            for result in results
            if result.feature_importance is not None and not result.feature_importance.empty
        ]
        if feature_tables:
            pd.concat(feature_tables, ignore_index=True).to_parquet(
                run_dir / ABLATION_FEATURE_IMPORTANCE_FILENAME, index=False
            )
        shap_tables = [
            result.shap_values
            for result in results
            if result.shap_values is not None and not result.shap_values.empty
        ]
        if shap_tables:
            pd.concat(shap_tables, ignore_index=True).to_parquet(
                run_dir / "ablation_shap_values.parquet", index=False
            )
    metadata["ablations"] = {
        "skipped": list(skipped),
        "variant_definitions": {
            name: spec.description for name, spec in ABLATION_SPECS.items()
        },
        "results": [
            {
                "model": result.model,
                "setting": result.setting,
                "coin": result.coin,
                "seed": result.seed,
                "n_predictions": int(len(result.predictions)),
                "details": result.details,
            }
            for result in results
        ],
    }
    metadata_path.write_text(
        json.dumps(_json_safe(metadata), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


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
    results, _ = runner.run_matrix(
        models=[model],
        settings=[setting],
        coins=[coin],
        seed=seed,
    )
    return results[0]
