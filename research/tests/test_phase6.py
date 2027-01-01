from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
import yaml
from fastapi.testclient import TestClient

from cryptoverse.api.main import create_app
from cryptoverse.cli import main as cli_main
from tests.helpers import CONFIG_PATH


def _write_config(
    tmp_path: Path,
    *,
    coins: list[str] | None = None,
    demo_paths: bool = False,
    rate_limit: int = 1000,
) -> Path:
    config_data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    config_data["data"]["coins"] = coins or ["BTC"]
    config_data["api"]["rate_limit_per_minute"] = rate_limit
    if demo_paths:
        config_data["data"]["raw_dir"] = "data/demo/raw"
        config_data["data"]["interim_dir"] = "data/demo/interim"
        config_data["data"]["processed_dir"] = "data/demo/processed"
        config_data["data"]["labels_dir"] = "data/demo/labels"
        config_data["data"]["results_dir"] = "data/demo/results"
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    config_path = config_dir / "config.yaml"
    config_path.write_text(yaml.safe_dump(config_data, sort_keys=False), encoding="utf-8")
    return config_path


def _assert_metadata(payload: dict) -> None:
    assert isinstance(payload["model_version"], str) and payload["model_version"]
    parsed = datetime.fromisoformat(payload["last_updated"].replace("Z", "+00:00"))
    assert parsed.tzinfo is not None


def _write_market_features(path: Path) -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    rows = []
    for index in range(3):
        rows.append(
            {
                "coin": "BTC",
                "timestamp_utc": start + timedelta(hours=index),
                "open": 100.0 + index,
                "high": 101.0 + index,
                "low": 99.0 + index,
                "close": 100.5 + index,
                "volume": 10.0 + index,
                "return_lag_1": 0.001,
                "return_lag_2": 0.002,
                "return_lag_3": 0.003,
                "return_lag_6": 0.004,
                "return_lag_12": 0.005,
                "return_lag_24": 0.006,
                "volatility_24h": 0.01,
                "rsi_14": 50.0,
                "macd": 0.1,
                "macd_signal": 0.05,
                "macd_hist": 0.05,
                "volume_change": 0.2,
                "hour_sin": 0.0,
                "hour_cos": 1.0,
                "day_of_week_sin": 0.0,
                "day_of_week_cos": 1.0,
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(path, index=False)


def _write_hourly_features(path: Path) -> None:
    start = datetime(2025, 1, 1, tzinfo=UTC)
    rows = []
    for index in range(3):
        rows.append(
            {
                "coin": "BTC",
                "timestamp_utc": start + timedelta(hours=index),
                "S_news": -0.2 + index * 0.1,
                "dS_news": 0.01 * index,
                "D_news": 0.4,
                "A_news": 0.7,
                "S_plain_news": -0.1 + index * 0.1,
                "missing_news": False,
                "S_crowd": 0.2,
                "dS_crowd": -0.01,
                "D_crowd": 0.5,
                "A_crowd": 0.8,
                "S_plain_crowd": 0.1,
                "missing_crowd": False,
                "I_influencer": None,
                "regime": "bull",
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(path, index=False)


def _write_run(
    results_dir: Path,
    run_id: str,
    *,
    created_at: str,
    git_hash: str = "abc123def4567890",
    raw_dir: str = "data/raw",
    with_backtest: bool = True,
    results_filename: str = "aggregate_metrics.parquet",
) -> Path:
    run_dir = results_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    metadata = {
        "run_id": run_id,
        "created_at_utc": created_at,
        "git_hash": git_hash,
        "git_dirty": False,
        "seed": 7,
        "coins": ["BTC"],
        "models": ["xgboost"],
        "settings": ["A"],
        "results": [{"coin": "BTC", "model": "xgboost", "setting": "A", "seed": 7}],
        "skipped": [],
        "config_snapshot": {"data": {"raw_dir": raw_dir}},
    }
    (run_dir / "run_metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    pd.DataFrame(
        [
            {"model": "xgboost", "setting": "A", "coin": "BTC", "mae": 0.01 + index}
            for index in range(5)
        ]
    ).to_parquet(run_dir / results_filename, index=False)
    if with_backtest:
        pd.DataFrame(
            [
                {"model": "xgboost", "setting": "A", "coin": "BTC", "net_return": 0.01 * index}
                for index in range(3)
            ]
        ).to_parquet(run_dir / "backtest.parquet", index=False)
    (run_dir / "report.md").write_text("# synthetic report\n", encoding="utf-8")
    return run_dir


def test_api_empty_data_errors_metadata_and_openapi(tmp_path: Path) -> None:
    config_path = _write_config(tmp_path, rate_limit=1000)
    app = create_app(config_path=config_path)
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        payload = health.json()
        assert payload["status"] == "ok"
        assert payload["service"] == "cryptoverse"
        _assert_metadata(payload)
        assert health.headers["X-Model-Version"]
        assert health.headers["X-Last-Updated"]

        coins = client.get("/coins")
        assert coins.status_code == 200
        body = coins.json()
        assert body["total"] == 1
        assert body["items"] == [
            {"coin": "BTC", "has_market_features": False, "has_hourly_features": False}
        ]
        assert body["synthetic_demo"] is False
        _assert_metadata(body)

        for path in (
            "/prices?coin=BTC",
            "/sentiment?coin=BTC&stream=news",
            "/features?coin=BTC",
        ):
            response = client.get(path)
            assert response.status_code == 503, path
            body = response.json()
            assert "detail" in body
            _assert_metadata(body)

        experiments = client.get("/experiments")
        assert experiments.status_code == 200
        assert experiments.json()["items"] == []
        assert experiments.json()["total"] == 0
        _assert_metadata(experiments.json())

        missing_run = client.get("/experiments/missing/results")
        assert missing_run.status_code == 404
        _assert_metadata(missing_run.json())
        missing_backtest = client.get("/backtest/missing")
        assert missing_backtest.status_code == 404
        _assert_metadata(missing_backtest.json())
        assert client.get("/experiments/bad$id/results").status_code == 404

        predict = client.post(
            "/predict",
            json={
                "coin": "BTC",
                "hour": "2025-01-01T00:00:00Z",
                "model": "xgboost",
                "setting": "A",
            },
        )
        assert predict.status_code == 503
        assert "no saved XGBoost model artifact" in predict.json()["detail"]
        _assert_metadata(predict.json())

        assert client.get("/openapi.json").status_code == 200
        assert client.get("/docs").status_code == 200
        openapi = client.get("/openapi.json").json()
        for path in (
            "/health",
            "/coins",
            "/prices",
            "/sentiment",
            "/features",
            "/experiments",
            "/experiments/{run_id}/results",
            "/backtest/{run_id}",
            "/predict",
        ):
            assert path in openapi["paths"], path


def test_api_prices_sentiment_features_filters_and_pagination(tmp_path: Path) -> None:
    config_path = _write_config(tmp_path, demo_paths=True)
    processed = tmp_path / "data" / "demo" / "processed"
    _write_market_features(processed / "market_features.parquet")
    _write_hourly_features(processed / "hourly_features.parquet")
    app = create_app(config_path=config_path)
    with TestClient(app) as client:
        coins = client.get("/coins").json()
        assert coins["synthetic_demo"] is True
        assert coins["items"] == [
            {"coin": "BTC", "has_market_features": True, "has_hourly_features": True}
        ]

        prices = client.get(
            "/prices",
            params={
                "coin": "BTC",
                "start": "2025-01-01T01:00:00Z",
                "end": "2025-01-01T03:00:00Z",
                "limit": 1,
                "offset": 0,
            },
        )
        assert prices.status_code == 200
        body = prices.json()
        assert body["total"] == 2
        assert len(body["items"]) == 1
        assert body["items"][0]["timestamp_utc"].startswith("2025-01-01T01:00:00")
        assert body["source"] == "market_features.parquet"
        assert body["synthetic_demo"] is True
        _assert_metadata(body)
        second_page = client.get(
            "/prices",
            params={
                "coin": "BTC",
                "start": "2025-01-01T01:00:00Z",
                "end": "2025-01-01T03:00:00Z",
                "limit": 1,
                "offset": 1,
            },
        ).json()
        assert second_page["items"][0]["timestamp_utc"].startswith("2025-01-01T02:00:00")

        news = client.get("/sentiment", params={"coin": "BTC", "stream": "news", "limit": 2})
        assert news.status_code == 200
        news_body = news.json()
        assert news_body["total"] == 3
        assert len(news_body["items"]) == 2
        assert news_body["items"][0]["stream"] == "news"
        assert news_body["items"][0]["S"] == pytest.approx(-0.2)
        assert news_body["items"][0]["missing"] is False
        assert news_body["synthetic_demo"] is True
        _assert_metadata(news_body)

        influencer = client.get(
            "/sentiment", params={"coin": "BTC", "stream": "influencer", "limit": 1}
        ).json()
        assert influencer["items"][0]["I_influencer"] is None

        features = client.get("/features", params={"coin": "BTC", "limit": 1, "offset": 1})
        assert features.status_code == 200
        features_body = features.json()
        assert features_body["total"] == 3
        assert features_body["complete"] is True
        assert features_body["source"] == "hourly_features.parquet"
        assert len(features_body["items"]) == 1
        assert features_body["items"][0]["timestamp_utc"].startswith("2025-01-01T01:00:00")
        assert features_body["synthetic_demo"] is True
        _assert_metadata(features_body)

        # Invalid inputs are rejected before reading data.
        assert client.get("/prices", params={"coin": "DOGE"}).status_code == 422
        assert (
            client.get(
                "/prices",
                params={
                    "coin": "BTC",
                    "start": "2025-01-02T00:00:00Z",
                    "end": "2025-01-01T00:00:00Z",
                },
            ).status_code
            == 422
        )
        assert (
            client.get("/prices", params={"coin": "BTC", "start": "2025-01-01T00:00:00"})
            .status_code
            == 422
        )
        assert client.get("/sentiment", params={"coin": "BTC", "stream": "other"}).status_code == 422
        assert client.get("/features", params={"coin": "BTC", "limit": 0}).status_code == 422
        assert client.get("/features", params={"coin": "BTC", "limit": 1001}).status_code == 422


def test_api_features_falls_back_to_market_features(tmp_path: Path) -> None:
    config_path = _write_config(tmp_path)
    processed = tmp_path / "data" / "processed"
    _write_market_features(processed / "market_features.parquet")
    with TestClient(create_app(config_path=config_path)) as client:
        response = client.get("/features", params={"coin": "BTC", "limit": 2})
        assert response.status_code == 200
        body = response.json()
        assert body["complete"] is False
        assert body["source"] == "market_features.parquet"
        assert body["total"] == 3
        assert len(body["items"]) == 2


def test_api_experiments_results_backtest_and_synthetic_flag(tmp_path: Path) -> None:
    config_path = _write_config(tmp_path)
    results_dir = tmp_path / "data" / "results"
    _write_run(
        results_dir,
        "run-old",
        created_at="2025-01-01T00:00:00Z",
        git_hash="1111111111111111",
    )
    _write_run(
        results_dir,
        "run-new",
        created_at="2025-01-02T00:00:00Z",
        git_hash="2222222222222222",
        raw_dir="data/demo/raw",
    )
    _write_run(
        results_dir,
        "run-no-backtest",
        created_at="2025-01-03T00:00:00Z",
        git_hash="3333333333333333",
        with_backtest=False,
        results_filename="metrics.parquet",
    )
    with TestClient(create_app(config_path=config_path)) as client:
        listing = client.get("/experiments", params={"limit": 2, "offset": 0})
        assert listing.status_code == 200
        body = listing.json()
        assert body["total"] == 3
        assert len(body["items"]) == 2
        assert body["items"][0]["run_id"] == "run-no-backtest"
        assert body["items"][1]["run_id"] == "run-new"
        assert body["items"][1]["synthetic_demo"] is True
        assert body["items"][0]["synthetic_demo"] is False
        assert body["synthetic_demo"] is True
        _assert_metadata(body)

        page_two = client.get("/experiments", params={"limit": 2, "offset": 2}).json()
        assert [item["run_id"] for item in page_two["items"]] == ["run-old"]
        assert page_two["items"][0]["has_report"] is True
        assert page_two["items"][0]["n_results"] == 1

        results = client.get(
            "/experiments/run-old/results", params={"limit": 2, "offset": 1}
        )
        assert results.status_code == 200
        result_body = results.json()
        assert result_body["run_id"] == "run-old"
        assert result_body["total"] == 5
        assert len(result_body["items"]) == 2
        assert result_body["results_source"] == "aggregate_metrics.parquet"
        assert result_body["metadata"]["git_hash"] == "1111111111111111"
        assert result_body["metadata"]["synthetic_demo"] is False
        assert result_body["synthetic_demo"] is False
        assert result_body["model_version"].startswith("cryptoverse-research-")
        assert "111111111111" in result_body["model_version"]
        _assert_metadata(result_body)

        fallback = client.get("/experiments/run-no-backtest/results").json()
        assert fallback["results_source"] == "metrics.parquet"
        assert fallback["synthetic_demo"] is False
        assert fallback["metadata"]["synthetic_demo"] is False

        demo_results = client.get("/experiments/run-new/results").json()
        assert demo_results["synthetic_demo"] is True
        assert demo_results["metadata"]["synthetic_demo"] is True

        backtest = client.get("/backtest/run-new", params={"limit": 2, "offset": 0})
        assert backtest.status_code == 200
        backtest_body = backtest.json()
        assert backtest_body["total"] == 3
        assert len(backtest_body["items"]) == 2
        assert backtest_body["items"][0]["model"] == "xgboost"
        assert backtest_body["source"] == "backtest.parquet"
        assert backtest_body["synthetic_demo"] is True
        assert "222222222222" in backtest_body["model_version"]
        _assert_metadata(backtest_body)

        assert client.get("/backtest/run-no-backtest").status_code == 503
        assert client.get("/experiments/unknown/results").status_code == 404


def test_api_rate_limit_returns_metadata(tmp_path: Path) -> None:
    config_path = _write_config(tmp_path, rate_limit=2)
    with TestClient(create_app(config_path=config_path)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/health").status_code == 200
        limited = client.get("/health")
        assert limited.status_code == 429
        assert limited.headers["Retry-After"].isdigit()
        assert limited.headers["X-Model-Version"]
        body = limited.json()
        assert body["detail"] == "rate limit exceeded"
        _assert_metadata(body)


def test_phase6_predict_uses_saved_model_latest_features_and_never_trains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_phase4_models import _write_synthetic_environment

    config_path = _write_synthetic_environment(tmp_path)
    assert cli_main(
        ["filter", "--config", str(config_path)]
    ) == 0
    assert cli_main(
        ["features", "--config", str(config_path), "--coin", "BTC"]
    ) == 0
    assert cli_main(
        [
            "train",
            "--config",
            str(config_path),
            "--coin",
            "BTC",
            "--models",
            "xgboost,credsent_xgb",
            "--settings",
            "A,C",
            "--run-id",
            "api-e2e",
            "--seed",
            "3",
        ]
    ) == 0
    run_dir = tmp_path / "data" / "results" / "api-e2e"
    models_dir = run_dir / "models"
    manifests = [
        (path, json.loads(path.read_text(encoding="utf-8")))
        for path in models_dir.glob("*/manifest.json")
    ]
    assert manifests
    manifest_models = {(item["model"], item["setting"]) for _, item in manifests}
    assert ("xgboost", "A") in manifest_models
    assert ("credsent_xgb", "C") in manifest_models
    manifest_path, manifest = next(
        (path, item)
        for path, item in manifests
        if item["model"] == "xgboost" and item["setting"] == "A"
    )
    assert manifest["artifact_format"] == "cryptoverse-xgboost-v1"
    assert manifest["feature_names"]
    assert (manifest_path.parent / manifest["regressor_file"]).exists()

    market_path = tmp_path / "data" / "processed" / "market_features.parquet"
    market = pd.read_parquet(market_path)
    latest = market.loc[market["coin"] == "BTC", "timestamp_utc"].max()
    latest_dt = pd.Timestamp(latest)
    if latest_dt.tzinfo is None:
        latest_dt = latest_dt.tz_localize("UTC")
    latest_iso = latest_dt.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")

    def _snapshot() -> dict[str, tuple[int, str]]:
        snapshot: dict[str, tuple[int, str]] = {}
        for path in sorted(tmp_path.rglob("*")):
            if path.is_file() and "config" not in path.parts:
                snapshot[str(path.relative_to(tmp_path))] = (
                    path.stat().st_size,
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                )
        return snapshot

    def _forbid_training(*args, **kwargs):
        raise AssertionError("API request must never train a model")

    import xgboost as xgb

    monkeypatch.setattr(
        "cryptoverse.evaluation.experiment.ExperimentRunner.run_matrix",
        _forbid_training,
    )
    monkeypatch.setattr(xgb.XGBRegressor, "fit", _forbid_training)
    monkeypatch.setattr(xgb.XGBClassifier, "fit", _forbid_training)

    before = _snapshot()
    with TestClient(create_app(config_path=config_path)) as client:
        experiments = client.get("/experiments").json()
        assert any(item["run_id"] == "api-e2e" for item in experiments["items"])
        results = client.get("/experiments/api-e2e/results")
        assert results.status_code == 200
        assert results.json()["results_source"] == "metrics.parquet"
        backtest = client.get("/backtest/api-e2e")
        assert backtest.status_code == 200
        assert backtest.json()["total"] > 0

        prices = client.get("/prices", params={"coin": "BTC", "limit": 2})
        assert prices.status_code == 200
        assert prices.json()["total"] > 0
        sentiment = client.get(
            "/sentiment", params={"coin": "BTC", "stream": "news", "limit": 2}
        )
        assert sentiment.status_code == 200
        assert sentiment.json()["total"] > 0

        response = client.post(
            "/predict",
            json={
                "coin": "BTC",
                "hour": latest_iso,
                "model": "xgboost",
                "setting": "A",
                "run_id": "api-e2e",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["run_id"] == "api-e2e"
        assert body["coin"] == "BTC"
        assert body["model"] == "xgboost"
        assert body["setting"] == "A"
        assert body["feature_timestamp_utc"].startswith(latest_iso[:-1])
        assert body["feature_source"] == "market_features.parquet"
        assert 0.0 <= body["p_up"] <= 1.0
        assert isinstance(body["y_hat_return"], float)
        assert body["position"] in (0, 1)
        assert body["threshold"] >= 0.5
        assert body["trained_until_utc"] is not None
        assert body["synthetic_demo"] is False
        assert body["model_version"].startswith("api-e2e:xgboost:A:seed3:fold")
        _assert_metadata(body)
        # The artifact is chosen from the newest exported fold and is deterministic.
        second = client.post(
            "/predict",
            json={
                "coin": "BTC",
                "hour": latest_iso,
                "model": "xgboost",
                "setting": "A",
                "run_id": "api-e2e",
            },
        )
        assert second.status_code == 200
        assert second.json()["y_hat_return"] == pytest.approx(body["y_hat_return"])
        assert second.json()["p_up"] == pytest.approx(body["p_up"])

        defaulted = client.post("/predict", json={"coin": "BTC", "hour": latest_iso})
        assert defaulted.status_code == 200, defaulted.text
        assert defaulted.json()["model"] == "xgboost"
        assert defaulted.json()["setting"] == "A"
        assert defaulted.json()["run_id"] == "api-e2e"

        credsent = client.post(
            "/predict",
            json={"coin": "BTC", "hour": latest_iso, "model": "credsent_xgb"},
        )
        assert credsent.status_code == 200, credsent.text
        credsent_body = credsent.json()
        assert credsent_body["model"] == "credsent_xgb"
        assert credsent_body["setting"] == "C"
        assert credsent_body["feature_source"] == "hourly_features.parquet"
        assert "credsent_xgb:C" in credsent_body["model_version"]
        assert 0.0 <= credsent_body["p_up"] <= 1.0

        # Missing artifacts / invalid inputs / missing historical features fail visibly.
        missing_artifact = client.post(
            "/predict",
            json={
                "coin": "BTC",
                "hour": latest_iso,
                "model": "xgboost",
                "setting": "B",
            },
        )
        assert missing_artifact.status_code == 503
        _assert_metadata(missing_artifact.json())

        wrong_setting = client.post(
            "/predict",
            json={
                "coin": "BTC",
                "hour": latest_iso,
                "model": "credsent_xgb",
                "setting": "A",
            },
        )
        assert wrong_setting.status_code == 422
        _assert_metadata(wrong_setting.json())

        naive_hour = client.post(
            "/predict",
            json={"coin": "BTC", "hour": "2025-03-01T00:00:00", "setting": "A"},
        )
        assert naive_hour.status_code == 422
        _assert_metadata(naive_hour.json())

        unknown_coin = client.post(
            "/predict",
            json={"coin": "DOGE", "hour": latest_iso, "setting": "A"},
        )
        assert unknown_coin.status_code == 422
        _assert_metadata(unknown_coin.json())

        no_features = client.post(
            "/predict",
            json={
                "coin": "BTC",
                "hour": "2024-01-01T00:00:00Z",
                "model": "xgboost",
                "setting": "A",
                "run_id": "api-e2e",
            },
        )
        assert no_features.status_code == 503
        assert "no stored features" in no_features.json()["detail"]
        _assert_metadata(no_features.json())

    after = _snapshot()
    assert after == before
