from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cryptoverse.cli import main as cli_main
from cryptoverse.config import load_config
from cryptoverse.evaluation.experiment import ExperimentRunner
from cryptoverse.evaluation.intervals import (
    aggregate_interval_metrics,
    conformal_interval_bounds,
    conformal_quantile,
    interval_metrics,
)
from cryptoverse.models.ml import fit_predict_xgboost, fit_svr_model, predict_svr
from tests.test_phase4_models import _write_synthetic_environment


def _config_with_intervals(tmp_path: Path, **overrides: object) -> Path:
    config_path = _write_synthetic_environment(tmp_path)
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    data["intervals"] = {
        "enabled": True,
        "coverage": 0.9,
        "calibration_fraction": 0.15,
        **overrides,
    }
    config_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return config_path


def test_conformal_quantile_uses_finite_sample_rank_and_absolute_residuals() -> None:
    residuals = [-0.01, 0.02, -0.03, 0.04]
    # n=4: ceil((4+1)*0.5)=3 -> third smallest absolute residual.
    assert conformal_quantile(residuals, 0.5) == pytest.approx(0.03)
    # ceil((4+1)*0.8)=4 -> largest absolute residual.
    assert conformal_quantile(residuals, 0.8) == pytest.approx(0.04)
    # When the finite-sample rank exceeds n, use the conservative maximum.
    assert conformal_quantile(np.arange(1.0, 10.0), 0.95) == pytest.approx(9.0)
    # Exact 90% quantile on ten residuals: ceil(11*0.9)=10 -> max; 80% -> 9th.
    ten = np.arange(1.0, 11.0)
    assert conformal_quantile(ten, 0.9) == pytest.approx(10.0)
    assert conformal_quantile(ten, 0.8) == pytest.approx(9.0)

    for bad in (0.0, 1.0, -0.1, 1.1):
        with pytest.raises(ValueError, match="strictly between"):
            conformal_quantile(residuals, bad)
    with pytest.raises(ValueError, match="at least one"):
        conformal_quantile([], 0.9)
    with pytest.raises(ValueError, match="finite"):
        conformal_quantile([0.0, np.nan], 0.9)
    with pytest.raises(ValueError, match="1D"):
        conformal_quantile(np.zeros((2, 2)), 0.9)


def test_conformal_bounds_and_deterministic_coverage() -> None:
    y_hat = np.array([0.0, 0.0, 0.0])
    radius = conformal_quantile([0.02, -0.01, 0.03, -0.01], 0.8)
    lower, upper = conformal_interval_bounds(y_hat, radius)
    assert radius == pytest.approx(0.03)
    assert np.allclose(lower, -0.03)
    assert np.allclose(upper, 0.03)
    y_true = np.array([0.03, -0.03, 0.0])
    frame = pd.DataFrame(
        {
            "y_true_return": y_true,
            "lower_return": lower,
            "upper_return": upper,
            "interval_width": upper - lower,
            "covered": (y_true >= lower) & (y_true <= upper),
            "regime": ["bull", "bear", "bull"],
        }
    )
    overall = interval_metrics(frame).set_index("segment").loc["overall"]
    assert overall["n"] == 3
    assert overall["coverage"] == pytest.approx(1.0)
    assert overall["mean_width"] == pytest.approx(0.06)

    with pytest.raises(ValueError, match="non-negative"):
        conformal_interval_bounds(y_hat, -0.01)
    with pytest.raises(ValueError, match="finite"):
        conformal_interval_bounds([0.0, np.nan], 0.01)


def test_interval_metrics_overall_per_regime_and_seed_aggregation() -> None:
    frame = pd.DataFrame(
        {
            "y_true_return": [0.01, -0.005, 0.02, -0.01],
            "lower_return": [0.0, -0.01, 0.01, -0.03],
            "upper_return": [0.02, 0.0, 0.03, 0.01],
            "interval_width": [0.02, 0.01, 0.02, 0.04],
            "covered": [True, True, True, False],
            "regime": ["bull", "bull", "bear", "high-vol"],
        }
    )
    result = interval_metrics(frame).set_index("segment")
    assert result.loc["overall", "n"] == 4
    assert result.loc["overall", "coverage"] == pytest.approx(0.75)
    assert result.loc["overall", "mean_width"] == pytest.approx(0.0225)
    assert result.loc["bull", "coverage"] == pytest.approx(1.0)
    assert result.loc["bear", "mean_width"] == pytest.approx(0.02)
    assert result.loc["high-vol", "coverage"] == pytest.approx(0.0)

    first = interval_metrics(frame)
    first[["model", "setting", "coin", "seed"]] = ["xgboost", "A", "BTC", 1]
    second_first = frame.copy()
    second_first["covered"] = True
    second = interval_metrics(second_first)
    second[["model", "setting", "coin", "seed"]] = ["xgboost", "A", "BTC", 2]
    aggregate = aggregate_interval_metrics(pd.concat([first, second], ignore_index=True))
    overall = aggregate[
        (aggregate["model"] == "xgboost")
        & (aggregate["coin"] == "BTC")
        & (aggregate["segment"] == "overall")
    ].iloc[0]
    assert overall["n_seeds"] == 2
    assert overall["coverage_mean"] == pytest.approx(0.875)
    assert overall["coverage_std"] == pytest.approx(0.176776695)
    assert overall["mean_width_mean"] == pytest.approx(0.0225)


def test_ml_models_return_calibration_forecasts() -> None:
    rng = np.random.default_rng(31)
    X_fit = rng.normal(size=(40, 3))
    X_val = rng.normal(size=(8, 3))
    X_test = rng.normal(size=(10, 3))
    X_calibration = rng.normal(size=(7, 3))
    y_fit = X_fit[:, 0] * 0.01 + rng.normal(scale=0.002, size=40)
    y_val = X_val[:, 0] * 0.01 + rng.normal(scale=0.002, size=8)
    cfg = load_config(Path(__file__).resolve().parents[1] / "config/config.yaml").models.xgboost
    cfg = cfg.model_copy(update={"max_depth": 2, "early_stopping_rounds": 5})

    xgb_forecast = fit_predict_xgboost(
        X_fit,
        y_fit,
        (y_fit > 0).astype(int),
        X_val,
        y_val,
        (y_val > 0).astype(int),
        X_test,
        cfg,
        17,
        X_calibration=X_calibration,
    )
    assert xgb_forecast.calibration_y_hat_return is not None
    assert len(xgb_forecast.calibration_y_hat_return) == len(X_calibration)
    assert np.isfinite(xgb_forecast.calibration_y_hat_return).all()
    assert xgb_forecast.details["n_calibration"] == len(X_calibration)

    svr_fit = fit_svr_model(
        X_fit,
        y_fit,
        X_val,
        y_val,
        c_grid=[0.1, 1.0],
        epsilon_grid=[0.01],
    )
    svr_forecast = predict_svr(svr_fit, X_test, X_calibration=X_calibration)
    assert svr_forecast.calibration_y_hat_return is not None
    assert len(svr_forecast.calibration_y_hat_return) == len(X_calibration)
    assert np.isfinite(svr_forecast.calibration_y_hat_return).all()
    assert svr_forecast.details["n_calibration"] == len(X_calibration)

    with pytest.raises(ValueError, match="same number of columns"):
        fit_predict_xgboost(
            X_fit,
            y_fit,
            (y_fit > 0).astype(int),
            X_val,
            y_val,
            (y_val > 0).astype(int),
            X_test,
            cfg,
            17,
            X_calibration=X_calibration[:, :2],
        )


def test_interval_calibration_does_not_use_test_targets(tmp_path: Path) -> None:
    config_path = _config_with_intervals(tmp_path)
    runner = ExperimentRunner(load_config(config_path), tmp_path, run_id="interval-leak")
    folds = runner._prepare_coin_folds("BTC", ["A"], need_sentiment=False, seed=5)
    fold = folds[0]
    _, first_details, _, _, _, first_intervals = runner._predict_fold("xgboost", "A", 5, fold)
    assert first_intervals is not None
    poisoned = fold.__class__(
        fold=fold.fold,
        train=fold.train,
        test=fold.test.assign(target_return=999.0, target_direction=1),
        regime_by_timestamp=fold.regime_by_timestamp,
        context=fold.context,
        bot_stats=fold.bot_stats,
    )
    _, second_details, _, _, _, second_intervals = runner._predict_fold(
        "xgboost", "A", 5, poisoned
    )
    assert second_intervals is not None
    assert first_details["interval"] == second_details["interval"]
    assert first_details["interval"]["calibration_n"] > 0
    assert first_details["interval"]["calibration_n"] < len(fold.train)
    assert np.allclose(first_intervals["lower_return"], second_intervals["lower_return"])
    assert np.allclose(first_intervals["upper_return"], second_intervals["upper_return"])
    assert np.allclose(first_intervals["interval_width"], second_intervals["interval_width"])


def test_cli_intervals_end_to_end_and_report(tmp_path: Path) -> None:
    config_path = _config_with_intervals(tmp_path)
    rc = cli_main(
        [
            "train",
            "--config",
            str(config_path),
            "--coin",
            "BTC",
            "--models",
            "naive,arima,xgboost",
            "--settings",
            "A",
            "--run-id",
            "intervals-e2e",
            "--seed",
            "5",
            "--intervals",
        ]
    )
    assert rc == 0
    run_dir = tmp_path / "data" / "results" / "intervals-e2e"
    for filename in ("interval_predictions.parquet", "interval_metrics.parquet", "run_metadata.json"):
        assert (run_dir / filename).exists(), filename

    predictions = pd.read_parquet(run_dir / "predictions.parquet")
    intervals = pd.read_parquet(run_dir / "interval_predictions.parquet")
    metrics = pd.read_parquet(run_dir / "interval_metrics.parquet")
    assert set(intervals["model"]) == {"naive", "arima", "xgboost"}
    assert len(intervals) == len(predictions)
    assert "lower_return" not in predictions.columns
    assert (intervals["interval_width"] >= 0).all()
    assert (intervals["lower_return"] <= intervals["upper_return"]).all()
    assert intervals["covered"].isin([True, False]).all()
    assert set(intervals["target_coverage"]) == {0.9}
    assert set(metrics["segment"]) == {"overall", "bull", "bear", "high-vol"}
    assert metrics["coverage"].between(0.0, 1.0).all()

    metadata = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    assert metadata["intervals"]["enabled"] is True
    assert metadata["intervals"]["method"] == "split_conformal_abs_residual"
    assert metadata["intervals"]["target_coverage"] == pytest.approx(0.9)
    assert metadata["intervals"]["n_predictions"] == len(intervals)
    assert all(
        fold["interval"]["calibration_n"] > 0
        for result in metadata["results"]
        for fold in result["details"]["folds"]
    )

    assert cli_main(["eval", "--config", str(config_path), "--run-id", "intervals-e2e"]) == 0
    assert (run_dir / "interval_aggregate.parquet").exists()
    assert (run_dir / "interval_aggregate.csv").exists()
    assert cli_main(["report", "--config", str(config_path), "--run-id", "intervals-e2e"]) == 0
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "Prediction intervals (split conformal)" in report
    assert "interval_predictions.parquet" in report
    report_json = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert report_json["has_intervals"] is True
    assert "interval_predictions.parquet" in report_json["artifacts"]
    assert "interval_aggregate.csv" in report_json["artifacts"]
