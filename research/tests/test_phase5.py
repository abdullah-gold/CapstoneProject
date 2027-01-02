from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cryptoverse.cli import main as cli_main
from cryptoverse.config import DLConfig
from cryptoverse.evaluation.backtest import backtest, select_threshold
from cryptoverse.evaluation.dm_test import diebold_mariano, holm_correction
from cryptoverse.evaluation.report import run_report
from cryptoverse.models.dl import build_sequence_windows, fit_predict_neural
from tests.helpers import load_default_config


def test_backtest_costs() -> None:
    p_up = [0.9, 0.9, 0.1, 0.9]
    returns = [0.01, 0.02, 0.03, 0.01]
    fee = 0.001
    slippage = 0.0005
    result = backtest(p_up, returns, fee, slippage, threshold=0.5)
    # positions [1, 1, 0, 1], changes on bars 0, 2 and 3
    assert result.trade_count == 3
    assert result.gross_return == pytest.approx(0.04)
    assert result.net_return == pytest.approx(0.04 - 3 * (fee + slippage))
    assert result.net_return < result.gross_return
    assert result.buy_hold_return == pytest.approx(sum(returns))
    assert result.active_bars == 3
    assert result.win_rate == pytest.approx(1.0)

    no_trades = backtest(p_up, returns, fee, slippage, threshold=0.95)
    assert no_trades.trade_count == 0
    assert no_trades.net_return == 0.0
    assert no_trades.max_drawdown == 0.0
    assert math.isnan(no_trades.win_rate)


def test_threshold_selection_prefers_highest_validation_net_return() -> None:
    p_up = [0.6, 0.6, 0.95, 0.4]
    returns = [0.01, -0.02, -0.05, 0.02]
    threshold = select_threshold(p_up, returns, fee=0.0, slippage=0.0, grid=[0.5, 0.7, 0.9])
    # 0.7 avoids the losing high-confidence trade; 0.9 trades only the loss.
    assert threshold == 0.7


def test_dm_symmetry() -> None:
    rng = np.random.default_rng(3)
    e1 = rng.normal(0.0, 0.01, size=80)
    e2 = e1 * 0.8 + rng.normal(0.0, 0.002, size=80)
    for loss in ("squared", "absolute"):
        first = diebold_mariano(e1, e2, loss=loss, h=1)
        swapped = diebold_mariano(e2, e1, loss=loss, h=1)
        assert first.statistic == pytest.approx(-swapped.statistic, abs=1e-12)
        assert first.p_value == pytest.approx(swapped.p_value, abs=1e-12)
        assert first.mean_loss_diff == pytest.approx(-swapped.mean_loss_diff, abs=1e-12)
        assert 0.0 <= first.p_value <= 1.0

    # HLN correction uses the small-sample factor for h=1 and T observations.
    differential = e1**2 - e2**2
    n = len(differential)
    raw = differential.mean() / math.sqrt(differential.var(ddof=0) / n)
    expected = raw * math.sqrt((n - 1) / n)
    assert diebold_mariano(e1, e2, loss="squared", h=1).statistic == pytest.approx(expected)

    adjusted = holm_correction([0.01, 0.04, 0.03])
    assert adjusted == pytest.approx([0.03, 0.06, 0.06])
    with pytest.raises(ValueError):
        holm_correction([0.5, 1.2])


def test_report_renders_disabled_filter_threshold_tuning(tmp_path: Path) -> None:
    run_dir = tmp_path / "disabled-tuning"
    run_dir.mkdir()
    pd.DataFrame(
        [
            {
                "model": "xgboost",
                "setting": "A",
                "coin": "BTC",
                "seed": 1,
                "segment": "overall",
                "n": 1,
                "mae": 0.1,
                "rmse": 0.1,
                "smape": 10.0,
                "directional_accuracy": 0.5,
            }
        ]
    ).to_parquet(run_dir / "metrics.parquet", index=False)
    metadata = {
        "run_id": "disabled-tuning",
        "config_snapshot": {
            "filtering": {
                "tau_age_days": 7,
                "tau_followers": 10,
                "tau_karma": 10,
                "duplicate_cosine_threshold": 0.85,
            },
            "sources": {"influencer": {"enabled": False}},
        },
        "tuning": {
            "filter_thresholds": {
                "evaluated": True,
                "n_coin_folds": 1,
                "folds": [
                    {
                        "coin": "BTC",
                        "fold": 0,
                        "tuned": False,
                        "reason": "threshold tuning disabled for this call",
                        "configured": {
                            "tau_age_days": 7,
                            "tau_followers": 10,
                            "tau_karma": 10,
                        },
                        "theta": {
                            "value": 0.85,
                            "tuned": False,
                            "reason": "no duplicate-pair annotation exists",
                        },
                    }
                ],
            },
            "influencer": {"evaluated": False, "n_coin_folds": 0, "folds": []},
        },
    }
    (run_dir / "run_metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    report = run_report(run_dir).read_text(encoding="utf-8")
    assert "tuning was disabled or produced no selection" in report
    assert "threshold tuning disabled for this call" in report
    assert "configured values `(7, 10, 10)` kept" in report
    assert "Duplicate threshold theta: `0.85`" in report
    assert "age=None" not in report


def test_sequence_windows_use_only_past_context() -> None:
    timestamps = pd.date_range(datetime(2025, 3, 1, tzinfo=UTC), periods=12, freq="1h")
    features = np.arange(12 * 2, dtype=float).reshape(12, 2)
    targets = timestamps[[0, 4, 6]]
    windows, valid = build_sequence_windows(features, timestamps, targets, 3)
    assert valid.tolist() == [False, True, True]
    assert np.array_equal(windows[1], features[2:5])
    mutated = features.copy()
    mutated[9:] = 9999.0
    windows_mutated, valid_mutated = build_sequence_windows(mutated, timestamps, targets, 3)
    assert valid_mutated.tolist() == valid.tolist()
    assert np.array_equal(windows_mutated[1], windows[1])
    assert np.array_equal(windows_mutated[2], windows[2])


@pytest.mark.parametrize("model_name", ["lstm", "gru", "transformer"])
def test_neural_models_reproducible_and_bounded(model_name: str) -> None:
    pytest.importorskip("torch")
    rng = np.random.default_rng(17 + len(model_name))
    X_fit = rng.normal(size=(12, 6, 4))
    X_val = rng.normal(size=(4, 6, 4))
    X_test = rng.normal(size=(3, 6, 4))
    y_fit = rng.normal(scale=0.005, size=12)
    y_val = rng.normal(scale=0.005, size=4)
    d_fit = (y_fit > 0).astype(int)
    d_val = (y_val > 0).astype(int)
    cfg = DLConfig(
        hidden_size=8,
        num_layers=1,
        dropout=0.0,
        transformer_layers=1,
        transformer_heads=2,
        d_model=8,
        learning_rate=0.001,
        max_epochs=2,
        patience=1,
        batch_size=8,
        huber_delta=1.0,
    )
    first = fit_predict_neural(
        model_name, X_fit, y_fit, d_fit, X_val, y_val, d_val, X_test, cfg, seed=7
    )
    second = fit_predict_neural(
        model_name, X_fit, y_fit, d_fit, X_val, y_val, d_val, X_test, cfg, seed=7
    )
    assert len(first.y_hat_return) == 3
    assert np.isfinite(first.y_hat_return).all()
    assert np.all((first.p_up >= 0.0) & (first.p_up <= 1.0))
    assert first.validation_p_up is not None and len(first.validation_p_up) == 4
    assert np.allclose(first.y_hat_return, second.y_hat_return, atol=1e-7)
    assert np.allclose(first.p_up, second.p_up, atol=1e-7)


def test_end_to_end_phase5_cli_report_and_ablations(tmp_path: Path) -> None:
    from tests.test_phase4_models import _write_synthetic_environment

    config_path = _write_synthetic_environment(tmp_path)
    rc = cli_main(
        [
            "train",
            "--config",
            str(config_path),
            "--coin",
            "BTC",
            "--models",
            "naive,arima,xgboost,credsent_xgb",
            "--settings",
            "A,B,C",
            "--run-id",
            "phase5-e2e",
            "--seed",
            "5",
            "--ablations",
            "--ablation-variants",
            "no_confidence",
        ]
    )
    assert rc == 0
    run_dir = tmp_path / "data" / "results" / "phase5-e2e"
    for filename in (
        "predictions.parquet",
        "metrics.parquet",
        "backtest.parquet",
        "feature_importance.parquet",
        "shap_values.parquet",
        "ablation_metrics.parquet",
        "ablation_backtest.parquet",
        "run_metadata.json",
    ):
        assert (run_dir / filename).exists(), filename
    metadata = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    assert metadata["intervals"]["enabled"] is False
    assert not (run_dir / "interval_predictions.parquet").exists()
    assert metadata["ablations"]["skipped"] == []
    assert {item["model"] for item in metadata["ablations"]["results"]} == {
        "credsent_xgb_ablation_no_confidence"
    }
    predictions = pd.read_parquet(run_dir / "predictions.parquet")
    assert {"naive", "arima", "xgboost", "credsent_xgb"} <= set(predictions["model"])
    assert "credsent_xgb" in set(predictions["model"])
    assert set(predictions.loc[predictions["model"] == "credsent_xgb", "setting"]) == {"C"}
    backtests = pd.read_parquet(run_dir / "backtest.parquet")
    assert {"net_return", "sharpe", "max_drawdown", "win_rate", "trade_count"}.issubset(
        backtests.columns
    )
    manifest_files = sorted((run_dir / "models").glob("*/manifest.json"))
    manifests = [json.loads(path.read_text(encoding="utf-8")) for path in manifest_files]
    assert manifests
    assert {item["model"] for item in manifests} == {"xgboost", "credsent_xgb"}
    assert {item["setting"] for item in manifests if item["model"] == "xgboost"} == {"A", "B", "C"}
    assert {item["setting"] for item in manifests if item["model"] == "credsent_xgb"} == {"C"}
    assert all(item["artifact_format"] == "cryptoverse-xgboost-v1" for item in manifests)
    assert all(item["feature_names"] for item in manifests)
    assert all(
        (path.parent / item["regressor_file"]).exists()
        for path, item in zip(manifest_files, manifests, strict=True)
    )

    assert (
        cli_main(["eval", "--config", str(config_path), "--run-id", "phase5-e2e"]) == 0
    )
    assert (run_dir / "evaluation_aggregate.parquet").exists()
    assert cli_main(["report", "--config", str(config_path), "--run-id", "phase5-e2e"]) == 0
    for filename in (
        "report.md",
        "report.json",
        "diebold_mariano.parquet",
        "aggregate_metrics.parquet",
        "bot_filter_summary.csv",
    ):
        assert (run_dir / filename).exists(), filename
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "Skipped combinations" in report
    assert "Data limitations and asset universe" in report
    assert "TESTDELIST" in report
    assert "Engagement snapshot limitation" in report
    assert "Tuning provenance" in report
    assert "Hard-filter thresholds (tuned on training-fold labels)" in report
    assert "Duplicate threshold theta" in report
    assert "Backtest" in report
    assert "CredSent-XGB ablation" in report
    assert "Diebold-Mariano" in report
    report_json = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert report_json["delisted_coins"] == ["TESTDELIST"]
    assert report_json["engagement_snapshot_limitation"]["evaluated"] is True
    assert report_json["tuning"]["filter_thresholds"]["evaluated"] is True


def test_neural_scaler_and_target_stats_use_fit_slice_only() -> None:
    pytest.importorskip("torch")
    from cryptoverse.models.dl import fit_sequence_scaler

    rng = np.random.default_rng(31)
    X_fit = rng.normal(loc=2.0, scale=3.0, size=(7, 4, 3))
    X_val = rng.normal(loc=-100.0, scale=1.0, size=(3, 4, 3))
    X_test = rng.normal(loc=500.0, scale=1.0, size=(2, 4, 3))
    y_fit = rng.normal(loc=0.001, scale=0.01, size=7)
    y_val = rng.normal(loc=9.0, scale=1.0, size=3)
    cfg = DLConfig(
        hidden_size=4,
        num_layers=1,
        dropout=0.0,
        transformer_layers=1,
        transformer_heads=2,
        d_model=4,
        learning_rate=0.001,
        max_epochs=1,
        patience=1,
        batch_size=4,
        huber_delta=1.0,
    )
    scaler = fit_sequence_scaler(X_fit)
    assert np.allclose(scaler.mean_, X_fit.reshape(-1, 3).mean(axis=0))
    assert np.allclose(scaler.scale_, X_fit.reshape(-1, 3).std(axis=0))
    forecast = fit_predict_neural(
        "lstm",
        X_fit,
        y_fit,
        (y_fit > 0).astype(int),
        X_val,
        y_val,
        (y_val > 0).astype(int),
        X_test,
        cfg,
        seed=3,
    )
    assert forecast.details["target_mean"] == pytest.approx(float(y_fit.mean()))
    assert forecast.details["target_std"] == pytest.approx(float(y_fit.std()))
    # Validation targets are not part of target scaling.
    assert abs(forecast.details["target_mean"] - float(y_val.mean())) > 1.0


def test_credsent_xgb_is_setting_c_only() -> None:
    from cryptoverse.models.credsent_xgb import fit_predict_credsent_xgb

    rng = np.random.default_rng(5)
    X_fit = rng.normal(size=(10, 3))
    y_fit = rng.normal(scale=0.01, size=10)
    cfg = load_default_config().models.xgboost.model_copy(
        update={"max_depth": 2, "early_stopping_rounds": 5}
    )
    with pytest.raises(ValueError, match="setting C"):
        fit_predict_credsent_xgb(
            X_fit,
            y_fit,
            (y_fit > 0).astype(int),
            X_fit,
            y_fit,
            (y_fit > 0).astype(int),
            X_fit,
            cfg,
            1,
            setting="A",
        )


def test_ablation_transforms_are_exact() -> None:
    from cryptoverse.evaluation.ablation import (
        ablation_drop_columns,
        apply_post_ablation,
    )

    base = pd.DataFrame(
        {
            "post_id": ["a", "b", "c"],
            "timestamp_utc": pd.date_range(datetime(2025, 3, 1, tzinfo=UTC), periods=3, freq="1h"),
            "source_type": ["news", "crowd", "crowd"],
            "kappa": [0, 1, 1],
            "cluster_id": ["x", "x", "y"],
            "cluster_size": [1, 2, 1],
            "novelty": [1.0, 0.5, 1.0],
            "bot_prob": [0.2, 0.8, 0.1],
            "trust": [1.0, 0.5, 0.5],
            "c": [0.9, 0.8, 0.7],
            "engagement_collected_at_utc": [None, None, None],
        }
    )
    unfiltered = apply_post_ablation(base, "no_hard_filter")
    assert (unfiltered["kappa"] == 1).all()
    no_conf = apply_post_ablation(base, "no_confidence")
    assert (no_conf["c"] == 1.0).all()
    uniform = apply_post_ablation(base, "uniform_weights")
    # kappa=0 post dropped, duplicate cluster collapsed, weights neutralized.
    assert list(uniform["post_id"]) == ["b", "c"]
    for column, value in (
        ("trust", 1.0),
        ("bot_prob", 0.0),
        ("novelty", 1.0),
        ("c", 1.0),
        ("kappa", 1),
    ):
        assert (uniform[column] == value).all()
    merged = apply_post_ablation(base, "merged_streams")
    assert list(merged["source_type"]) == ["news", "news", "news"]
    assert "S_crowd" in ablation_drop_columns("merged_streams")
    assert "S_news_x_bull" in ablation_drop_columns("no_regime_interactions")


def test_backtest_threshold_tuning_ignores_test_targets(tmp_path: Path) -> None:
    from cryptoverse.config import load_config
    from cryptoverse.evaluation.experiment import ExperimentRunner
    from tests.test_phase4_models import _write_synthetic_environment

    config_path = _write_synthetic_environment(tmp_path)
    config = load_config(config_path)
    runner = ExperimentRunner(config, tmp_path, run_id="leak-check")
    folds = runner._prepare_coin_folds("BTC", ["A"], need_sentiment=False, seed=3)
    fold = folds[0]
    _, first_details, _, _, _, _ = runner._predict_fold("xgboost", "A", 3, fold)
    poisoned = fold.__class__(
        fold=fold.fold,
        train=fold.train,
        test=fold.test.assign(target_return=999.0, target_direction=1),
        regime_by_timestamp=fold.regime_by_timestamp,
        context=fold.context,
        bot_stats=fold.bot_stats,
    )
    _, second_details, _, _, _, _ = runner._predict_fold("xgboost", "A", 3, poisoned)
    assert first_details["threshold"] == second_details["threshold"]
    assert first_details["threshold"] in config.backtest.threshold_grid


def test_end_to_end_neural_models_and_report(tmp_path: Path) -> None:
    import yaml

    from tests.test_phase4_models import _write_synthetic_environment

    config_path = _write_synthetic_environment(tmp_path)
    config_data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config_data["models"]["neural_seeds"] = 2
    config_data["models"]["dl"].update(
        {
            "hidden_size": 8,
            "num_layers": 1,
            "dropout": 0.0,
            "transformer_layers": 1,
            "transformer_heads": 2,
            "d_model": 8,
            "max_epochs": 2,
            "patience": 1,
            "batch_size": 16,
        }
    )
    config_path.write_text(yaml.safe_dump(config_data, sort_keys=False), encoding="utf-8")
    rc = cli_main(
        [
            "train",
            "--config",
            str(config_path),
            "--coin",
            "BTC",
            "--models",
            "lstm,gru,transformer",
            "--settings",
            "A",
            "--run-id",
            "neural-e2e",
            "--seed",
            "11",
            "--intervals",
        ]
    )
    assert rc == 0
    run_dir = tmp_path / "data" / "results" / "neural-e2e"
    predictions = pd.read_parquet(run_dir / "predictions.parquet")
    assert set(predictions["model"]) == {"lstm", "gru", "transformer"}
    for model in ("lstm", "gru", "transformer"):
        model_rows = predictions[predictions["model"] == model]
        assert set(model_rows["seed"]) == {11, 12}
        assert np.isfinite(model_rows["y_hat_return"]).all()
        assert ((model_rows["p_up"] >= 0) & (model_rows["p_up"] <= 1)).all()
    intervals = pd.read_parquet(run_dir / "interval_predictions.parquet")
    assert set(intervals["model"]) == {"lstm", "gru", "transformer"}
    assert len(intervals) == len(predictions)
    assert np.isfinite(intervals["interval_width"]).all()
    assert cli_main(["report", "--config", str(config_path), "--run-id", "neural-e2e"]) == 0
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "mean ± std over seeds" in report
    assert "Prediction intervals (split conformal)" in report


def test_dl_config_requires_d_model_divisible_by_heads() -> None:
    from pydantic import ValidationError

    values = load_default_config().models.dl.model_dump()
    values["d_model"] = 10
    values["transformer_heads"] = 4
    with pytest.raises(ValidationError, match="divisible"):
        DLConfig(**values)
