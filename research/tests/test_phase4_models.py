from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cryptoverse.cli import main as cli_main
from cryptoverse.evaluation.experiment import (
    training_labels_for_fold,
)
from cryptoverse.evaluation.metrics import REGIME_SEGMENTS, metrics
from cryptoverse.evaluation.walk_forward import walk_forward_folds
from cryptoverse.models.baselines import ARIMA_ORDER_GRID, fit_arima_order, predict_arima, predict_naive
from cryptoverse.models.ml import fit_predict_xgboost, fit_svr_model, predict_svr, split_train_validation
from cryptoverse.regime.regime import fit_regime
from cryptoverse.schemas import Prediction, RawPost, ScoredPost
from tests.helpers import CONFIG_PATH, load_default_config, make_raw_post

T0 = datetime(2025, 3, 1, 0, 0, tzinfo=UTC)


def _metric_expected_smape(y_true: np.ndarray, y_hat: np.ndarray) -> float:
    values = []
    for actual, predicted in zip(y_true, y_hat, strict=True):
        denominator = abs(actual) + abs(predicted)
        values.append(0.0 if denominator == 0 else 2.0 * abs(predicted - actual) / denominator)
    return float(np.mean(values) * 100.0)


def test_metrics_overall_and_per_regime() -> None:
    y_true = np.array([0.01, -0.02, 0.03, 0.0])
    y_hat = np.array([0.02, -0.01, 0.02, -0.01])
    regimes = ["bull", "bear", "high-vol", "bull"]
    result = metrics(y_true, y_hat, regimes)
    assert list(result["segment"]) == ["overall", *REGIME_SEGMENTS]

    overall = result.set_index("segment").loc["overall"]
    assert overall["n"] == 4
    assert overall["mae"] == pytest.approx(0.01)
    assert overall["rmse"] == pytest.approx(0.01)
    assert overall["smape"] == pytest.approx(_metric_expected_smape(y_true, y_hat))
    assert overall["directional_accuracy"] == pytest.approx(1.0)

    bull = result.set_index("segment").loc["bull"]
    assert bull["n"] == 2
    assert bull["mae"] == pytest.approx(0.01)
    assert bull["directional_accuracy"] == pytest.approx(1.0)

    bear = result.set_index("segment").loc["bear"]
    assert bear["n"] == 1
    assert bear["mae"] == pytest.approx(0.01)

    with pytest.raises(ValueError):
        metrics(y_true[:2], y_hat, regimes)
    with pytest.raises(ValueError):
        metrics(y_true, y_hat, ["sideways", "bull", "bear", "bear"])


def test_metric_empty_regime_reports_n_zero() -> None:
    result = metrics([0.01, -0.01], [0.02, -0.02], ["bull", "bull"])
    row = result.set_index("segment").loc["bear"]
    assert row["n"] == 0
    assert math.isnan(float(row["mae"]))


def test_naive_baseline_uses_previous_direction() -> None:
    test = pd.DataFrame(
        {
            "timestamp_utc": [T0, T0 + timedelta(hours=1)],
            "return_lag_1": [0.004, -0.002],
        }
    )
    forecast = predict_naive(pd.DataFrame(), test)
    assert np.allclose(forecast.y_hat_return, [0.0, 0.0])
    assert np.allclose(forecast.p_up, [1.0, 0.0])


def test_arima_order_and_forecast_ignore_test_targets_and_future_values() -> None:
    rng = np.random.default_rng(7)
    returns = 0.001 + 0.004 * rng.normal(size=80)
    train_times = pd.date_range(T0, periods=len(returns), freq="1h")
    train = pd.DataFrame({"timestamp_utc": train_times, "target_return": returns})
    test_times = pd.date_range(train_times[-1] + timedelta(hours=2), periods=4, freq="1h")
    test = pd.DataFrame(
        {
            "timestamp_utc": test_times,
            "target_return": [999.0, -999.0, 0.0, 1.0],
        }
    )
    order, aic = fit_arima_order(returns)
    assert order in ARIMA_ORDER_GRID
    assert math.isfinite(aic)

    first = predict_arima(train, test)
    poisoned = test.copy()
    poisoned["target_return"] = -poisoned["target_return"]
    second = predict_arima(train, poisoned)
    assert first.details["order"] == list(order)
    assert np.allclose(first.y_hat_return, second.y_hat_return)
    assert first.p_up.tolist() == second.p_up.tolist()


def test_scalers_and_cutoffs_fit_on_train() -> None:
    rng = np.random.default_rng(11)
    X_fit = rng.normal(loc=0.0, scale=1.0, size=(30, 2))
    X_val = rng.normal(loc=5.0, scale=2.0, size=(6, 2))
    y_fit = 0.1 * X_fit[:, 0] - 0.05 * X_fit[:, 1] + rng.normal(scale=0.01, size=30)
    y_val = 0.1 * X_val[:, 0] - 0.05 * X_val[:, 1] + rng.normal(scale=0.01, size=6)
    X_test = np.full((3, 2), 1000.0)
    fit = fit_svr_model(
        X_fit,
        y_fit,
        X_val,
        y_val,
        c_grid=[0.1, 1.0],
        epsilon_grid=[0.01],
    )
    scaler = fit.pipeline.named_steps["scaler"]
    full_train = np.concatenate([X_fit, X_val], axis=0)
    # The final SVR scaler is fit on the whole training fold (fit + validation
    # slice), never on test data.
    assert np.allclose(scaler.mean_, full_train.mean(axis=0))
    assert np.allclose(scaler.scale_, full_train.std(axis=0))
    assert not np.allclose(scaler.mean_, np.concatenate([full_train, X_test]).mean(axis=0))
    assert fit.n_train == len(full_train)
    forecast = predict_svr(fit, X_test)
    assert len(forecast.y_hat_return) == len(X_test)
    assert np.isfinite(forecast.y_hat_return).all()

    split_frame = pd.DataFrame(
        {
            "timestamp_utc": pd.date_range(T0, periods=10, freq="1h"),
            "target_return": np.arange(10, dtype=float),
        }
    )
    fit_slice, val_slice = split_train_validation(split_frame, 0.2)
    assert fit_slice["timestamp_utc"].max() < val_slice["timestamp_utc"].min()
    assert len(fit_slice) == 8 and len(val_slice) == 2

    # Regime cut-offs use only bars at or before train_end; future prices do
    # not change the threshold.
    prices = pd.DataFrame(
        {
            "timestamp_utc": pd.date_range(T0, periods=80, freq="1h"),
            "close": 100.0 * np.exp(np.cumsum(rng.normal(0.0, 0.005, size=80))),
        }
    )
    train_end = prices["timestamp_utc"].iloc[59]
    cutoffs = fit_regime(prices, train_end, 0.8, vol_window_hours=24)
    clipped = prices[prices["timestamp_utc"] <= train_end].copy()
    clipped_cutoffs = fit_regime(clipped, train_end, 0.8, vol_window_hours=24)
    assert cutoffs.vol_threshold == pytest.approx(clipped_cutoffs.vol_threshold)

    # Bot-model training labels come only from posts available by the end of
    # the training fold.
    labels = pd.DataFrame({"post_id": ["before", "at-end", "after"], "label": [0, 1, 0]})
    raw_posts = pd.DataFrame(
        {
            "post_id": ["before", "at-end", "after"],
            "timestamp_utc": [
                train_end - timedelta(hours=2),
                train_end + timedelta(minutes=30),
                train_end + timedelta(hours=1),
            ],
        }
    )
    selected = training_labels_for_fold(
        labels,
        raw_posts,
        pd.Timestamp(train_end),
        pd.Timedelta(hours=1),
    )
    assert list(selected["post_id"]) == ["before", "at-end"]


def test_seeds_reproducible() -> None:
    rng = np.random.default_rng(21)
    X_fit = rng.normal(size=(40, 3))
    X_val = rng.normal(size=(8, 3))
    y_fit = X_fit[:, 0] * 0.01 + rng.normal(scale=0.002, size=40)
    y_val = X_val[:, 0] * 0.01 + rng.normal(scale=0.002, size=8)
    X_test = rng.normal(size=(10, 3))
    cfg = load_default_config().models.xgboost
    cfg = cfg.model_copy(update={"max_depth": 2, "early_stopping_rounds": 5})

    first = fit_predict_xgboost(
        X_fit,
        y_fit,
        (y_fit > 0).astype(int),
        X_val,
        y_val,
        (y_val > 0).astype(int),
        X_test,
        cfg,
        123,
    )
    second = fit_predict_xgboost(
        X_fit,
        y_fit,
        (y_fit > 0).astype(int),
        X_val,
        y_val,
        (y_val > 0).astype(int),
        X_test,
        cfg,
        123,
    )
    assert np.array_equal(first.y_hat_return, second.y_hat_return)
    assert np.array_equal(first.p_up, second.p_up)


def _synthetic_klines(hours: int, seed: int = 5) -> list[list[object]]:
    rng = np.random.default_rng(seed)
    price = 30000.0
    klines: list[list[object]] = []
    for hour in range(hours):
        open_price = price
        close_price = open_price * math.exp(float(rng.normal(0.0, 0.003)))
        high = max(open_price, close_price) * 1.001
        low = min(open_price, close_price) * 0.999
        volume = float(rng.uniform(10.0, 100.0))
        open_ms = int((datetime(2025, 3, 1, tzinfo=UTC) + timedelta(hours=hour)).timestamp() * 1000)
        klines.append(
            [
                open_ms,
                round(open_price, 6),
                round(high, 6),
                round(low, 6),
                round(close_price, 6),
                round(volume, 6),
                open_ms + 3_599_999,
                round(volume * close_price, 6),
                10,
                round(volume * 0.5, 6),
                round(volume * close_price * 0.5, 6),
                "0",
            ]
        )
        price = close_price
    return klines


def _write_synthetic_environment(tmp_path: Path, *, hours: int = 132) -> Path:
    from cryptoverse.ingest.storage import append_raw_klines, append_raw_posts

    base_dir = tmp_path
    raw_dir = base_dir / "data" / "raw"
    labels_dir = base_dir / "data" / "labels"
    processed_dir = base_dir / "data" / "processed"
    cfg_dir = base_dir / "config"
    for path in (raw_dir, labels_dir, processed_dir, cfg_dir):
        path.mkdir(parents=True, exist_ok=True)

    config_data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    config_data["data"]["coins"] = ["BTC"]
    # Synthetic fixture only: hourly bars, independent of the shipped 4h config.
    config_data["data"]["frequency"] = "1h"
    # Synthetic fixture only: verifies delisted assets are recorded, not dropped.
    config_data["data"]["delisted_coins"] = ["TESTDELIST"]
    config_data["sources"]["influencer"]["enabled"] = False
    config_data["walk_forward"] = {
        "train_min_share": 0.5,
        "test_window_days": 1,
        "step_days": 1,
        "embargo_bars": 1,
    }
    config_data["models"]["validation_fraction"] = 0.2
    config_data["models"]["xgboost"]["max_depth"] = 2
    config_data["models"]["xgboost"]["early_stopping_rounds"] = 5
    config_data["models"]["svr_c_grid"] = [0.1, 1.0]
    config_data["models"]["svr_epsilon_grid"] = [0.01]
    config_path = cfg_dir / "config.yaml"
    config_path.write_text(yaml.safe_dump(config_data, sort_keys=False), encoding="utf-8")
    trust_data = yaml.safe_load(
        (CONFIG_PATH.parent / "source_trust.yaml").read_text(encoding="utf-8")
    )
    trust_data["feeds"] = [
        {
            "name": "synthetic-feed",
            "url": "https://example.invalid/feed.xml",
            "tier": "tier_1",
            "enabled": True,
            "language": "en",
        }
    ]
    (cfg_dir / "source_trust.yaml").write_text(
        yaml.safe_dump(trust_data, sort_keys=False), encoding="utf-8"
    )

    start = datetime(2025, 3, 1, tzinfo=UTC)
    klines = _synthetic_klines(hours)
    append_raw_klines(
        raw_dir,
        "BTC",
        "BTCUSDT",
        "1h",
        klines,
        collected_at=start + timedelta(days=hours // 24 + 2),
    )

    posts: list[RawPost] = []
    label_rows: list[dict[str, object]] = []
    score_rows: list[dict[str, object]] = []
    for index in range(hours):
        is_bot = index % 5 == 0
        is_news = index % 2 == 0
        timestamp = start + timedelta(hours=index, minutes=10)
        if is_news:
            text = (
                f"Synthetic news item {index} about BTC market update "
                + ("guaranteed pump airdrop click https://example.invalid/promo" if is_bot else "research commentary")
            )
            post = make_raw_post(
                f"syn-{index:04d}",
                timestamp_utc=timestamp,
                source_type="news",
                platform="rss",
                coin="BTC",
                text=text,
                author_id="synthetic-feed",
                engagement={"likes": 0, "reposts": 0, "replies": 0},
                engagement_collected_at_utc=None,
            )
        else:
            text = (
                f"Synthetic Reddit thread {index} on BTC "
                + (
                    "100x guaranteed airdrop click https://example.invalid/claim $BTC"
                    if is_bot
                    else "long-term discussion"
                )
            )
            post = make_raw_post(
                f"syn-{index:04d}",
                timestamp_utc=timestamp,
                source_type="crowd",
                platform="reddit",
                coin="BTC",
                text=text,
                author_id=f"synthetic-user-{index}",
                account_created_utc=timestamp - (timedelta(days=1) if is_bot else timedelta(days=500)),
                karma=3 if is_bot else 5000,
                subreddit="Bitcoin",
                engagement={"likes": 2, "reposts": 0, "replies": 1},
                engagement_collected_at_utc=timestamp + timedelta(minutes=10),
            )
        posts.append(post)
        label_rows.append({"post_id": post.post_id, "label": int(is_bot)})
        p_pos, p_neu, p_neg = (
            (0.7, 0.2, 0.1) if index % 3 == 0 else (0.1, 0.2, 0.7)
        )
        score_rows.append(
            {
                "post_id": post.post_id,
                "p_pos": p_pos,
                "p_neu": p_neu,
                "p_neg": p_neg,
                "s": p_pos - p_neg,
                "c": max(p_pos, p_neu, p_neg),
                "trust": 0.5,
                "w": 0.1,
            }
        )
    append_raw_posts(raw_dir, posts)
    pd.DataFrame(label_rows).to_csv(labels_dir / "bot_labels.csv", index=False)
    scored = pd.DataFrame(score_rows)
    # Validate through the schema too so the fixture matches production data.
    for row in scored.to_dict("records"):
        ScoredPost.model_validate(row)
    scored.to_parquet(processed_dir / "scored_posts.parquet", index=False)
    return config_path


def test_end_to_end_synthetic_xgboost_abc(tmp_path: Path) -> None:
    config_path = _write_synthetic_environment(tmp_path)
    rc = cli_main(
        [
            "train",
            "--config",
            str(config_path),
            "--coin",
            "BTC",
            "--models",
            "xgboost",
            "--settings",
            "A,B,C",
            "--run-id",
            "e2e",
            "--seed",
            "9",
        ]
    )
    assert rc == 0
    run_dir = tmp_path / "data" / "results" / "e2e"
    predictions_path = run_dir / "predictions.parquet"
    metrics_path = run_dir / "metrics.parquet"
    metadata_path = run_dir / "run_metadata.json"
    assert predictions_path.exists()
    assert metrics_path.exists()
    assert metadata_path.exists()

    predictions = pd.read_parquet(predictions_path)
    metric_frame = pd.read_parquet(metrics_path)
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert set(predictions["setting"]) == {"A", "B", "C"}
    assert set(predictions["model"]) == {"xgboost"}
    assert set(predictions["coin"]) == {"BTC"}
    assert len(predictions) > 0
    assert metadata["seed"] == 9
    assert metadata["skipped"] == []
    assert metadata["asset_universe"]["coins"] == ["BTC"]
    assert metadata["asset_universe"]["delisted_coins"] == ["TESTDELIST"]
    engagement = metadata["data_limitations"]["engagement_snapshots"]
    assert engagement["evaluated"] is True
    assert engagement["n_coin_folds"] > 0
    assert engagement["total_post_rows_checked"] > 0
    assert engagement["fallback_to_one_total"] > 0
    assert "engagement_factor=1" in engagement["rule"]
    filter_tuning = metadata["tuning"]["filter_thresholds"]
    assert filter_tuning["evaluated"] is True
    assert filter_tuning["n_coin_folds"] > 0
    assert filter_tuning["folds"][0]["selected"] == {
        "tau_age_days": 7.0,
        "tau_followers": 10,
        "tau_karma": 10,
    }
    assert filter_tuning["folds"][0]["theta"]["tuned"] is False
    assert set(metric_frame["segment"]) == {"overall", *REGIME_SEGMENTS}
    assert set(metric_frame["setting"]) == {"A", "B", "C"}
    for row in predictions.to_dict("records"):
        Prediction.model_validate(row)
        assert 0.0 <= row["p_up"] <= 1.0

    rc_eval = cli_main(
        [
            "eval",
            "--config",
            str(config_path),
            "--run-id",
            "e2e",
        ]
    )
    assert rc_eval == 0
    assert (run_dir / "evaluation_summary.parquet").exists()
    summary = pd.read_parquet(run_dir / "evaluation_summary.parquet")
    assert set(summary["setting"]) == {"A", "B", "C"}
    assert set(summary["model"]) == {"xgboost"}


def test_walk_forward_folds_used_in_experiment_have_embargo(tmp_path: Path) -> None:
    # Guard the synthetic fixture assumption independently of the runner.
    timestamps = pd.date_range(T0, periods=60, freq="1h")
    config = load_default_config().model_copy(
        update={
            "walk_forward": load_default_config().walk_forward.model_copy(
                update={"train_min_share": 0.5, "test_window_days": 1, "step_days": 1, "embargo_bars": 1}
            )
        }
    )
    folds = list(walk_forward_folds(timestamps, config.walk_forward))
    assert folds
    embargo = pd.Timedelta(hours=config.walk_forward.embargo_bars)
    for fold in folds:
        assert fold.train_end + embargo < fold.test_start
