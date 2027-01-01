from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from cryptoverse.features.market_features import (
    MARKET_FEATURE_COLUMNS,
    RETURN_LAGS,
    compute_market_features,
    load_bars_from_raw,
    market_feature_columns,
    write_market_features,
)
from cryptoverse.ingest.storage import append_raw_klines

T0 = datetime(2025, 1, 1, 0, 0, tzinfo=UTC)


def make_bars(n: int = 100, start: datetime = T0) -> pd.DataFrame:
    timestamps = pd.date_range(start, periods=n, freq="h", tz="UTC")
    log_returns = 0.001 * np.sin(np.arange(n) / 4.0) + 0.0002
    close = 100.0 * np.exp(np.cumsum(log_returns))
    open_ = np.concatenate(([close[0]], close[:-1]))
    high = np.maximum(open_, close) * 1.002
    low = np.minimum(open_, close) * 0.998
    volume = 1000.0 + (np.arange(n) % 7) * 50.0
    return pd.DataFrame(
        {
            "timestamp_utc": timestamps,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


def expected_from_bars(bars: pd.DataFrame) -> pd.DataFrame:
    frame = bars.copy()
    close = frame["close"]
    log_return = np.log(close / close.shift(1))
    for lag in RETURN_LAGS:
        frame[f"return_lag_{lag}"] = log_return.shift(lag - 1)
    frame["volatility_24h"] = log_return.rolling(24, min_periods=24).std(ddof=0)
    previous_volume = frame["volume"].shift(1)
    frame["volume_change"] = (frame["volume"] - previous_volume) / previous_volume
    frame["target_return"] = log_return.shift(-1)
    return frame.set_index("timestamp_utc")


def test_market_features_columns_warmup_and_ranges() -> None:
    bars = make_bars(100)
    features = compute_market_features(bars, coin="BTC", freq="1h")

    assert list(features.columns) == [
        "timestamp_utc",
        "coin",
        "open",
        "high",
        "low",
        "close",
        "volume",
        *MARKET_FEATURE_COLUMNS,
        "target_return",
        "target_direction",
    ]
    assert len(features) == 67
    assert features["timestamp_utc"].iloc[0] == pd.Timestamp(bars["timestamp_utc"].iloc[33])
    assert features["timestamp_utc"].is_monotonic_increasing
    assert features["timestamp_utc"].is_unique
    assert (features["coin"] == "BTC").all()

    assert not features[list(MARKET_FEATURE_COLUMNS)].isna().any().any()
    assert (features["volatility_24h"] >= 0).all()
    assert features["rsi_14"].between(0, 100).all()
    assert np.allclose(features["macd_hist"], features["macd"] - features["macd_signal"])

    assert features["target_return"].iloc[-1] is np.nan or pd.isna(features["target_return"].iloc[-1])
    assert features["target_return"].iloc[:-1].notna().all()
    assert pd.isna(features["target_direction"].iloc[-1])
    assert features["target_direction"].iloc[:-1].notna().all()


def test_market_feature_values_match_definitions() -> None:
    bars = make_bars(100)
    features = compute_market_features(bars, coin="BTC").set_index("timestamp_utc")
    expected = expected_from_bars(bars)

    for column in [f"return_lag_{lag}" for lag in RETURN_LAGS] + ["volatility_24h", "volume_change"]:
        np.testing.assert_allclose(features[column], expected.loc[features.index, column], equal_nan=True)

    expected_target = expected["target_return"]
    np.testing.assert_allclose(
        features["target_return"].dropna(),
        expected_target.loc[features.index].dropna(),
    )
    valid_direction = features["target_direction"].dropna()
    np.testing.assert_array_equal(
        valid_direction.to_numpy(dtype=int),
        (features.loc[valid_direction.index, "target_return"] > 0).to_numpy(dtype=int),
    )

    timestamps = features.index
    hours = timestamps.hour.to_numpy(dtype=float)
    days = timestamps.dayofweek.to_numpy(dtype=float)
    np.testing.assert_allclose(features["hour_sin"], np.sin(2 * np.pi * hours / 24))
    np.testing.assert_allclose(features["hour_cos"], np.cos(2 * np.pi * hours / 24))
    np.testing.assert_allclose(features["day_of_week_sin"], np.sin(2 * np.pi * days / 7))
    np.testing.assert_allclose(features["day_of_week_cos"], np.cos(2 * np.pi * days / 7))


def test_return_lags_are_config_driven() -> None:
    bars = make_bars(100)
    features = compute_market_features(bars, return_lags=[1, 4])
    expected_columns = market_feature_columns((1, 4))

    assert list(features.columns)[-len(expected_columns) - 2 :] == [
        *expected_columns,
        "target_return",
        "target_direction",
    ]
    assert "return_lag_1" in features.columns
    assert "return_lag_4" in features.columns
    assert "return_lag_2" not in features.columns

    close = bars["close"]
    log_return = np.log(close / close.shift(1))
    np.testing.assert_allclose(features["return_lag_4"].to_numpy(), log_return.shift(3).iloc[33:].to_numpy())

    with pytest.raises(ValueError, match="at least one lag"):
        compute_market_features(bars, return_lags=[])
    with pytest.raises(ValueError, match="positive integers"):
        compute_market_features(bars, return_lags=[0])
    with pytest.raises(ValueError, match="duplicates"):
        compute_market_features(bars, return_lags=[1, 1])


def test_rsi_is_100_in_uptrend_and_0_in_downtrend() -> None:
    n = 60
    timestamps = pd.date_range(T0, periods=n, freq="h", tz="UTC")
    up_close = np.linspace(100.0, 160.0, n)
    down_close = np.linspace(160.0, 100.0, n)
    for close, expected_rsi in ((up_close, 100.0), (down_close, 0.0)):
        bars = pd.DataFrame(
            {
                "timestamp_utc": timestamps,
                "open": close,
                "high": close + 0.5,
                "low": close - 0.5,
                "close": close,
                "volume": np.full(n, 100.0),
            }
        )
        features = compute_market_features(bars)
        assert len(features) > 0
        assert np.allclose(features["rsi_14"], expected_rsi)


def test_no_future_in_features() -> None:
    bars = make_bars(90)
    cutoff_index = 69
    cutoff_time = bars["timestamp_utc"].iloc[cutoff_index]

    baseline = compute_market_features(bars)
    truncated = compute_market_features(bars.iloc[: cutoff_index + 1])

    feature_and_price_columns = ["open", "high", "low", "close", "volume", *MARKET_FEATURE_COLUMNS]
    baseline_past = baseline.loc[baseline["timestamp_utc"] <= cutoff_time, feature_and_price_columns].reset_index(
        drop=True
    )
    truncated_past = truncated.loc[truncated["timestamp_utc"] <= cutoff_time, feature_and_price_columns].reset_index(
        drop=True
    )
    pd.testing.assert_frame_equal(baseline_past, truncated_past)

    # Recomputing from data truncated at bar t gives identical features for bar t.
    bar_t = bars["timestamp_utc"].iloc[60]
    truncated_at_t = compute_market_features(bars.iloc[:61])
    row_full = baseline.loc[baseline["timestamp_utc"] == bar_t, feature_and_price_columns].reset_index(drop=True)
    row_truncated = truncated_at_t.loc[
        truncated_at_t["timestamp_utc"] == bar_t, feature_and_price_columns
    ].reset_index(drop=True)
    pd.testing.assert_frame_equal(row_full, row_truncated)

    # Changing future bars must not change past features.
    modified_bars = bars.copy()
    future = modified_bars["timestamp_utc"] > cutoff_time
    for column in ("open", "high", "low", "close", "volume"):
        modified_bars.loc[future, column] = modified_bars.loc[future, column] * 2.0
    modified = compute_market_features(modified_bars)
    modified_past = modified.loc[modified["timestamp_utc"] <= cutoff_time, feature_and_price_columns].reset_index(
        drop=True
    )
    pd.testing.assert_frame_equal(baseline_past, modified_past)

    # The target at the cutoff bar legitimately depends on the next bar.
    baseline_target = baseline.loc[baseline["timestamp_utc"] == cutoff_time, "target_return"].iloc[0]
    modified_target = modified.loc[modified["timestamp_utc"] == cutoff_time, "target_return"].iloc[0]
    assert not np.isclose(baseline_target, modified_target)


def test_hour_gap_does_not_shorten_lags() -> None:
    bars = make_bars(100)
    gap_time = bars["timestamp_utc"].iloc[50]
    bars_with_gap = bars.drop(index=50).reset_index(drop=True)
    features = compute_market_features(bars_with_gap)

    assert gap_time not in set(features["timestamp_utc"])
    assert not features[list(MARKET_FEATURE_COLUMNS)].isna().any().any()
    assert features["timestamp_utc"].iloc[0] >= bars["timestamp_utc"].iloc[33]

    previous_bar = bars["timestamp_utc"].iloc[49]
    previous_row = features.loc[features["timestamp_utc"] == previous_bar]
    assert len(previous_row) == 1
    assert pd.isna(previous_row["target_return"].iloc[0])


def test_market_feature_input_validation() -> None:
    bars = make_bars(40)

    naive = bars.copy()
    naive["timestamp_utc"] = naive["timestamp_utc"].dt.tz_localize(None)
    with pytest.raises(ValueError, match="timezone-aware"):
        compute_market_features(naive)

    duplicate = pd.concat([bars, bars.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="duplicate"):
        compute_market_features(duplicate)

    negative_volume = bars.copy()
    negative_volume.loc[0, "volume"] = -1.0
    with pytest.raises(ValueError, match="volume must be non-negative"):
        compute_market_features(negative_volume)

    zero_price = bars.copy()
    zero_price.loc[0, "close"] = 0.0
    with pytest.raises(ValueError, match="prices must be positive"):
        compute_market_features(zero_price)

    with pytest.raises(ValueError, match="missing columns"):
        compute_market_features(bars.drop(columns=["volume"]))
    with pytest.raises(ValueError, match="must not be empty"):
        compute_market_features(bars.iloc[:0])


def _kline_for(open_time: datetime, open_: float, close: float) -> list[object]:
    open_ms = int(open_time.timestamp() * 1000)
    return [
        open_ms,
        f"{open_:.8f}",
        f"{max(open_, close) * 1.001:.8f}",
        f"{min(open_, close) * 0.999:.8f}",
        f"{close:.8f}",
        "25.0",
        open_ms + 3_600_000 - 1,
        "0",
        10,
        "0",
        "0",
        "0",
    ]


def test_raw_roundtrip_to_features_parquet(tmp_path: Path) -> None:
    bars = make_bars(70)
    klines = [
        _kline_for(
            row.timestamp_utc.to_pydatetime(),
            float(row.open),
            float(row.close),
        )
        for row in bars.itertuples(index=False)
    ]
    raw_dir = tmp_path / "raw"
    append_raw_klines(raw_dir, "BTC", "BTCUSDT", "1h", klines, datetime(2025, 1, 5, tzinfo=UTC))

    loaded = load_bars_from_raw(raw_dir, "BTC", "BTCUSDT", "1h")
    assert len(loaded) == 70
    assert loaded["timestamp_utc"].is_monotonic_increasing
    np.testing.assert_allclose(loaded["close"], bars["close"].to_numpy(), rtol=1e-7)

    features = compute_market_features(loaded, coin="BTC")
    assert len(features) == 70 - 33
    out = tmp_path / "processed/market_features.parquet"
    write_market_features(features, out)
    written = pd.read_parquet(out)
    assert len(written) == len(features)
    assert {"timestamp_utc", "coin", *MARKET_FEATURE_COLUMNS, "target_return", "target_direction"} <= set(
        written.columns
    )
    assert written["target_return"].iloc[-1] is pd.NA or pd.isna(written["target_return"].iloc[-1])
    assert (written["coin"] == "BTC").all()
    assert written["timestamp_utc"].iloc[0] == pd.Timestamp(T0 + timedelta(hours=33))
