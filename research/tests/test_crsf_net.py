from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from cryptoverse.cli import main as cli_main
from cryptoverse.config import DLConfig
from cryptoverse.models.crsf_net import fit_predict_crsf_net
from tests.test_phase4_models import _write_synthetic_environment


def _tiny_dl_config() -> DLConfig:
    return DLConfig(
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


def test_crsf_net_reproducible_bounded_and_returns_calibration_forecasts() -> None:
    pytest.importorskip("torch")
    rng = np.random.default_rng(41)
    market_fit = rng.normal(size=(12, 6, 4))
    sentiment_fit = rng.normal(size=(12, 6, 3))
    regime_fit = rng.integers(0, 3, size=12)
    market_val = rng.normal(size=(4, 6, 4))
    sentiment_val = rng.normal(size=(4, 6, 3))
    regime_val = rng.integers(0, 3, size=4)
    market_test = rng.normal(size=(3, 6, 4))
    sentiment_test = rng.normal(size=(3, 6, 3))
    regime_test = rng.integers(0, 3, size=3)
    market_cal = rng.normal(size=(2, 6, 4))
    sentiment_cal = rng.normal(size=(2, 6, 3))
    regime_cal = rng.integers(0, 3, size=2)
    y_fit = rng.normal(scale=0.005, size=12)
    y_val = rng.normal(scale=0.005, size=4)
    cfg = _tiny_dl_config()

    def _run() -> object:
        return fit_predict_crsf_net(
            market_fit,
            sentiment_fit,
            regime_fit,
            y_fit,
            (y_fit > 0).astype(int),
            market_val,
            sentiment_val,
            regime_val,
            y_val,
            (y_val > 0).astype(int),
            market_test,
            sentiment_test,
            regime_test,
            cfg,
            seed=7,
            X_market_calibration=market_cal,
            X_sentiment_calibration=sentiment_cal,
            regime_calibration=regime_cal,
        )

    first = _run()
    second = _run()
    assert first.details["architecture"] == "two_branch_gru_regime_gate"
    assert first.details["n_features_market"] == 4
    assert first.details["n_features_sentiment"] == 3
    assert first.details["n_calibration"] == 2
    assert 0.0 <= first.details["gate_mean_test"] <= 1.0
    assert 0.0 <= first.details["gate_mean_validation"] <= 1.0
    assert len(first.y_hat_return) == 3
    assert np.isfinite(first.y_hat_return).all()
    assert np.all((first.p_up >= 0.0) & (first.p_up <= 1.0))
    assert first.validation_p_up is not None and len(first.validation_p_up) == 4
    assert first.calibration_y_hat_return is not None
    assert len(first.calibration_y_hat_return) == 2
    assert np.isfinite(first.calibration_y_hat_return).all()
    assert np.allclose(first.y_hat_return, second.y_hat_return, atol=1e-7)
    assert np.allclose(first.p_up, second.p_up, atol=1e-7)


def test_crsf_net_validates_branch_shapes_regimes_and_calibration_group() -> None:
    pytest.importorskip("torch")
    rng = np.random.default_rng(42)
    market = rng.normal(size=(5, 4, 3))
    sentiment = rng.normal(size=(5, 4, 2))
    regime = np.array([0, 1, 2, 0, 1])
    y = rng.normal(scale=0.01, size=5)
    cfg = _tiny_dl_config()

    with pytest.raises(ValueError, match="lengths differ"):
        fit_predict_crsf_net(
            market,
            sentiment[:4],
            regime,
            y,
            (y > 0).astype(int),
            market,
            sentiment,
            regime,
            y,
            (y > 0).astype(int),
            market,
            sentiment,
            regime,
            cfg,
            1,
        )
    with pytest.raises(ValueError, match="codes must be 0, 1 or 2"):
        fit_predict_crsf_net(
            market,
            sentiment,
            regime + 3,
            y,
            (y > 0).astype(int),
            market,
            sentiment,
            regime,
            y,
            (y > 0).astype(int),
            market,
            sentiment,
            regime,
            cfg,
            1,
        )
    with pytest.raises(ValueError, match="provided together"):
        fit_predict_crsf_net(
            market,
            sentiment,
            regime,
            y,
            (y > 0).astype(int),
            market,
            sentiment,
            regime,
            y,
            (y > 0).astype(int),
            market,
            sentiment,
            regime,
            cfg,
            1,
            X_market_calibration=market,
        )
    with pytest.raises(ValueError, match="share sequence length"):
        fit_predict_crsf_net(
            market,
            sentiment,
            regime,
            y,
            (y > 0).astype(int),
            market,
            sentiment,
            regime,
            y,
            (y > 0).astype(int),
            market[:3, :3, :],
            sentiment[:3, :3, :],
            regime[:3],
            cfg,
            1,
        )


def test_crsf_net_skips_visibly_without_setting_c(tmp_path: Path) -> None:
    from cryptoverse.config import load_config
    from cryptoverse.evaluation.experiment import ExperimentRunner

    config_path = _write_synthetic_environment(tmp_path)
    runner = ExperimentRunner(load_config(config_path), tmp_path, run_id="crsf-skip")
    with pytest.raises(RuntimeError, match="crsf_net requires setting C"):
        runner.run_matrix(models=["crsf_net"], settings=["A", "B"], coins=["BTC"], seed=1)


def test_crsf_net_setting_c_only_and_cli_end_to_end(tmp_path: Path) -> None:
    pytest.importorskip("torch")
    config_path = _write_synthetic_environment(tmp_path)
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    data["features"]["sequence_length"] = 6
    data["models"]["neural_seeds"] = 1
    data["models"]["dl"].update(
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
    config_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    rc = cli_main(
        [
            "train",
            "--config",
            str(config_path),
            "--coin",
            "BTC",
            "--models",
            "crsf_net",
            "--settings",
            "A,C",
            "--run-id",
            "crsf-e2e",
            "--seed",
            "9",
            "--intervals",
        ]
    )
    assert rc == 0
    run_dir = tmp_path / "data" / "results" / "crsf-e2e"
    predictions = pd.read_parquet(run_dir / "predictions.parquet")
    assert set(predictions["model"]) == {"crsf_net"}
    assert set(predictions["setting"]) == {"C"}
    assert set(predictions["seed"]) == {9}
    assert np.isfinite(predictions["y_hat_return"]).all()
    assert ((predictions["p_up"] >= 0.0) & (predictions["p_up"] <= 1.0)).all()
    intervals = pd.read_parquet(run_dir / "interval_predictions.parquet")
    assert set(intervals["model"]) == {"crsf_net"}
    assert len(intervals) == len(predictions)
    metadata = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    fold_details = metadata["results"][0]["details"]["folds"]
    assert fold_details[0]["architecture"] == "two_branch_gru_regime_gate"
    assert fold_details[0]["n_features_market"] > 0
    assert fold_details[0]["n_features_sentiment"] > 0
    assert fold_details[0]["n_calibration"] > 0
    assert "interval" in fold_details[0]
    assert cli_main(["report", "--config", str(config_path), "--run-id", "crsf-e2e"]) == 0
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "crsf_net" in report
    assert "Prediction intervals (split conformal)" in report
