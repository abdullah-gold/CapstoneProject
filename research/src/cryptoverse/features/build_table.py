"""Build the bar-frequency feature table from market, posts and fold inputs.

The artifact filename and column names remain ``hourly_features.parquet`` and
``HourlyFeature`` for contract compatibility even when configured bars are 4h.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from ..config import AppConfig
from ..evaluation.walk_forward import Fold
from ..regime.regime import RegimeCutoffs, fit_regime, label_regime
from ..schemas import HourlyFeature
from ..sentiment.influencer_signal import (
    estimate_beta,
    influencer_signal,
    tune_influencer_hyperparameters,
)
from ..sentiment.stream_features import stream_features
from .settings_abc import validate_setting

HOURLY_FEATURES_FILENAME = "hourly_features.parquet"


def _parse_utc(values: pd.Series, name: str) -> pd.Series:
    parsed = pd.to_datetime(values)
    if getattr(parsed.dt, "tz", None) is None:
        if parsed.isna().all():
            return parsed.dt.tz_localize("UTC")
        raise ValueError(f"{name} must be timezone-aware UTC")
    return parsed.dt.tz_convert("UTC")


def merge_post_tables(
    raw_posts: pd.DataFrame,
    filtered: pd.DataFrame,
    scored: pd.DataFrame,
) -> pd.DataFrame:
    """Join raw post metadata, filtering output and sentiment scores by post_id."""
    raw_required = {
        "post_id",
        "timestamp_utc",
        "source_type",
        "coin",
        "author_id",
        "engagement",
        "engagement_collected_at_utc",
    }
    filtered_required = {"post_id", "kappa", "cluster_id", "cluster_size", "novelty", "bot_prob"}
    scored_required = {"post_id", "p_pos", "p_neu", "p_neg", "s", "c", "trust", "w"}
    for label, frame, required in (
        ("raw posts", raw_posts, raw_required),
        ("filtered posts", filtered, filtered_required),
        ("scored posts", scored, scored_required),
    ):
        missing = required - set(frame.columns)
        if missing:
            raise ValueError(f"{label} are missing columns: {sorted(missing)}")
        if frame["post_id"].duplicated().any():
            raise ValueError(f"{label} contain duplicate post_id values")
    raw_ids = set(raw_posts["post_id"].astype(str))
    filtered_ids = set(filtered["post_id"].astype(str))
    scored_ids = set(scored["post_id"].astype(str))
    if raw_ids != filtered_ids or raw_ids != scored_ids:
        raise ValueError("raw, filtered and scored post_id sets must match")

    raw = raw_posts.copy()
    raw["post_id"] = raw["post_id"].astype(str)
    raw["timestamp_utc"] = _parse_utc(raw["timestamp_utc"], "timestamp_utc")
    filtered_frame = filtered.copy()
    filtered_frame["post_id"] = filtered_frame["post_id"].astype(str)
    scored_frame = scored.copy()
    scored_frame["post_id"] = scored_frame["post_id"].astype(str)
    overlap = (set(filtered_frame.columns) & set(scored_frame.columns)) - {"post_id"}
    if overlap:
        raise ValueError(f"filtered and scored inputs share columns: {sorted(overlap)}")
    merged = raw.merge(filtered_frame, on="post_id", how="inner", validate="one_to_one")
    merged = merged.merge(scored_frame, on="post_id", how="inner", validate="one_to_one")
    return merged


def _coin_frame(frame: pd.DataFrame, coin: str, label: str) -> pd.DataFrame:
    if "coin" not in frame.columns:
        if frame.empty:
            result = frame.copy()
            result["coin"] = []
            return result
        raise ValueError(f"{label} are missing column: coin")
    return frame[frame["coin"].astype(str) == str(coin)].copy()


def _align_stream(
    stream_frame: pd.DataFrame,
    market_timestamps: pd.DatetimeIndex,
    prefix: str,
) -> dict[str, np.ndarray]:
    indexed = stream_frame.set_index(pd.DatetimeIndex(stream_frame["timestamp_utc"]))
    indexed = indexed.reindex(market_timestamps)
    columns = {
        f"missing_{prefix}": indexed["missing"].fillna(True).astype(bool).to_numpy(),
        f"S_{prefix}": indexed["S"].fillna(0.0).astype(float).to_numpy(),
        f"dS_{prefix}": indexed["dS"].fillna(0.0).astype(float).to_numpy(),
        f"D_{prefix}": indexed["D"].fillna(0.0).astype(float).to_numpy(),
        f"A_{prefix}": indexed["A"].fillna(0.0).astype(float).to_numpy(),
        f"S_plain_{prefix}": indexed["S_plain"].fillna(0.0).astype(float).to_numpy(),
    }
    return columns


def build_feature_table(
    coin: str,
    setting: Literal["A", "B", "C"],
    fold: Fold | None,
    *,
    market_features: pd.DataFrame,
    scored_posts: pd.DataFrame,
    config: AppConfig,
    prices: pd.DataFrame | None = None,
    regime_cutoffs: RegimeCutoffs | None = None,
    beta: Mapping[str, float] | None = None,
    keep_context_rows: bool = False,
) -> pd.DataFrame:
    """Assemble and validate the configured-frequency features for one coin.

    ``scored_posts`` is the merged raw+filtered+scored frame. Regime cut-offs
    and influencer beta are fitted only from data up to ``fold.train_end``
    when a fold is provided; if ``fold`` is None they are fitted on the full
    supplied range for a preview artifact only. Evaluation must always pass a
    fold so no learned quantity touches test data.

    The returned table always contains all schema columns; use
    ``settings_abc.setting_feature_columns`` to select a model input setting.
    ``setting`` is validated and recorded in ``DataFrame.attrs``.
    """
    validate_setting(setting)
    if market_features.empty:
        raise ValueError("market_features must not be empty")
    market = _coin_frame(market_features, coin, "market_features")
    if market.empty:
        raise ValueError(f"no market features for coin {coin!r}")
    market["timestamp_utc"] = _parse_utc(market["timestamp_utc"], "timestamp_utc")
    if market["timestamp_utc"].duplicated().any():
        raise ValueError("market_features contain duplicate timestamps")
    market = market.sort_values("timestamp_utc").reset_index(drop=True)
    market_timestamps = pd.DatetimeIndex(market["timestamp_utc"])

    required_posts = {
        "timestamp_utc",
        "coin",
        "source_type",
        "s",
        "kappa",
        "cluster_id",
        "novelty",
        "bot_prob",
        "trust",
        "c",
    }
    missing_posts = required_posts - set(scored_posts.columns)
    if missing_posts:
        raise ValueError(f"scored_posts are missing columns: {sorted(missing_posts)}")
    posts = _coin_frame(scored_posts, coin, "scored_posts")
    if not posts.empty:
        posts["timestamp_utc"] = _parse_utc(posts["timestamp_utc"], "timestamp_utc")

    if prices is None:
        if "close" not in market.columns:
            raise ValueError("prices are required when market_features has no close column")
        price_frame = market[["timestamp_utc", "close"]].copy()
    else:
        if {"timestamp_utc", "close"} - set(prices.columns):
            raise ValueError("prices must contain timestamp_utc and close")
        price_frame = prices.copy()
        if "coin" in price_frame.columns:
            price_frame = _coin_frame(price_frame, coin, "prices")
        price_frame["timestamp_utc"] = _parse_utc(price_frame["timestamp_utc"], "timestamp_utc")

    freq = config.data.frequency
    train_end = fold.train_end if fold is not None else market_timestamps[-1]
    cutoffs = regime_cutoffs or fit_regime(
        price_frame,
        train_end,
        config.regime.high_vol_percentile,
        vol_window_hours=config.regime.vol_window_hours,
        freq=freq,
    )
    regimes_all = label_regime(price_frame, cutoffs, freq=freq)
    regimes = regimes_all.reindex(market_timestamps).to_numpy()
    if pd.isna(regimes).any():
        raise ValueError(
            "regime labels are missing for some market rows; pass prices including enough warm-up history"
        )

    market_rows: list[dict[str, object]] = [row for row in market.to_dict("records")]
    output_rows: list[dict[str, object]] = []
    stream_columns: dict[str, np.ndarray] = {}
    for stream in ("news", "crowd"):
        stream_frame = stream_features(
            posts,
            stream,
            config.sentiment.shrinkage_k,
            index=market_timestamps,
            coins=[coin],
            freq=freq,
        )
        stream_columns.update(_align_stream(stream_frame, market_timestamps, stream))

    influencer_rows: list[object]
    influencer_tuning: dict[str, Any] | None = None
    if config.sources.influencer.enabled:
        if "author_id" not in posts.columns:
            raise ValueError("scored_posts are missing author_id for influencer signal")
        influencer_posts = posts[posts["source_type"].astype(str).str.lower() == "influencer"]
        accessors = ["timestamp_utc", "author_id", "s", "coin"]
        if "source_type" in influencer_posts.columns:
            accessors.append("source_type")
        influencer_posts = influencer_posts[accessors]
        default_h = int(config.influencer.response_horizon_hours)
        default_tau = float(config.influencer.decay_tau_hours)
        selected_h = default_h
        selected_tau = default_tau
        if fold is not None and config.influencer.tune_on_validation:
            if "target_return" in market.columns:
                targets = pd.Series(
                    pd.to_numeric(market["target_return"], errors="coerce")
                    .astype(float)
                    .to_numpy(),
                    index=market_timestamps,
                )
            else:
                targets = pd.Series(np.nan, index=market_timestamps, dtype=float)
            influencer_tuning = tune_influencer_hyperparameters(
                influencer_posts,
                price_frame,
                fold.train_index,
                targets,
                validation_fraction=config.models.validation_fraction,
                h_grid=config.influencer.response_horizon_grid,
                tau_grid=config.influencer.decay_tau_grid,
                lam=config.influencer.beta_shrinkage_lambda,
                default_h=default_h,
                default_tau=default_tau,
                freq=freq,
            )
            selected_h = int(influencer_tuning["selected"]["response_horizon_hours"])
            selected_tau = float(influencer_tuning["selected"]["decay_tau_hours"])
        else:
            reason = (
                "influencer validation tuning disabled in config"
                if fold is not None
                else "full-range preview uses configured values (no fold)"
            )
            influencer_tuning = {
                "tuned": False,
                "reason": reason,
                "selected": {
                    "response_horizon_hours": default_h,
                    "decay_tau_hours": default_tau,
                },
                "configured": {
                    "response_horizon_hours": default_h,
                    "decay_tau_hours": default_tau,
                },
                "changed": False,
            }
        if beta is None:
            beta = estimate_beta(
                influencer_posts,
                price_frame,
                train_end,
                selected_h,
                config.influencer.beta_shrinkage_lambda,
                freq=freq,
            )
        signal = influencer_signal(
            influencer_posts,
            beta,
            selected_tau,
            market_timestamps,
            freq=freq,
        )
        influencer_rows = [float(value) for value in signal.to_numpy()]
    else:
        influencer_rows = [None] * len(market)

    for position, base_row in enumerate(market_rows):
        regime = str(regimes[position])
        s_news = float(stream_columns["S_news"][position])
        s_crowd = float(stream_columns["S_crowd"][position])
        row: dict[str, object] = dict(base_row)
        row["coin"] = str(coin)
        row["timestamp_utc"] = market_timestamps[position].to_pydatetime()
        for column, values in stream_columns.items():
            row[column] = bool(values[position]) if column.startswith("missing_") else float(values[position])
        row["I_influencer"] = influencer_rows[position]
        row["regime"] = regime
        row["S_news_x_bull"] = s_news if regime == "bull" else 0.0
        row["S_news_x_bear"] = s_news if regime == "bear" else 0.0
        row["S_news_x_high_vol"] = s_news if regime == "high-vol" else 0.0
        row["S_crowd_x_bull"] = s_crowd if regime == "bull" else 0.0
        row["S_crowd_x_bear"] = s_crowd if regime == "bear" else 0.0
        row["S_crowd_x_high_vol"] = s_crowd if regime == "high-vol" else 0.0
        target_return = row.get("target_return")
        if target_return is None or pd.isna(target_return):
            row["target_return"] = None
        else:
            row["target_return"] = float(target_return)
        target_direction = row.get("target_direction")
        if target_direction is None or pd.isna(target_direction):
            row["target_direction"] = None
        else:
            row["target_direction"] = int(target_direction)

        record = {name: row.get(name) for name in HourlyFeature.model_fields}
        validated = HourlyFeature.model_validate(record)
        output_rows.append(validated.model_dump())

    table = pd.DataFrame(output_rows, columns=list(HourlyFeature.model_fields))
    if fold is not None and not keep_context_rows:
        allowed = set(fold.train_index) | set(fold.test_index)
        table = table[table["timestamp_utc"].isin(allowed)].reset_index(drop=True)
    table.attrs["setting"] = setting
    table.attrs["coin"] = coin
    table.attrs["frequency"] = freq
    table.attrs["include_influencer"] = bool(config.sources.influencer.enabled)
    table.attrs["influencer_tuning"] = influencer_tuning
    return table


def write_hourly_features(features: pd.DataFrame, path: Path) -> None:
    """Write the feature table as Parquet (filename kept for contract stability)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    features.to_parquet(path, index=False)
