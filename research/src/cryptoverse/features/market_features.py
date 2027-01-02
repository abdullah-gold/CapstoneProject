"""Market features from configured-frequency OHLCV bars (1h or 4h).

Timing contract: for bar t (covering [t, t + freq)), every feature uses only
bars up to and including bar t (all information available at the close of bar
t). The target is the next bar's log return r(t+1) = ln(close(t+1) / close(t)).
Rows with incomplete features (warm-up or gaps) are dropped; the latest row can
have a null target because no next bar exists yet.

Frequency semantics: ``return_lag_k`` and the named indicators (``rsi_14``,
``macd``/``macd_signal``/``macd_hist``) are bar-based; column names stay stable
for schema compatibility when bars are 4h. ``volatility_24h`` is a wall-clock
24-hour trailing population standard deviation (24 bars at 1h, 6 bars at 4h).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from ..ingest.storage import read_raw_kline_records
from ..utils.frequency import bar_delta, bars_for_hours

REQUIRED_BAR_COLUMNS = ("timestamp_utc", "open", "high", "low", "close", "volume")
RETURN_LAGS = (1, 2, 3, 6, 12, 24)
_OTHER_MARKET_FEATURES = (
    "volatility_24h",
    "rsi_14",
    "macd",
    "macd_signal",
    "macd_hist",
    "volume_change",
    "hour_sin",
    "hour_cos",
    "day_of_week_sin",
    "day_of_week_cos",
)


def market_feature_columns(return_lags: Sequence[int] = RETURN_LAGS) -> tuple[str, ...]:
    """Return the ordered market feature column names for the given lag hours."""
    return tuple(f"return_lag_{lag}" for lag in return_lags) + _OTHER_MARKET_FEATURES


MARKET_FEATURE_COLUMNS = market_feature_columns()
MARKET_FEATURES_FILENAME = "market_features.parquet"


def _normalize_return_lags(return_lags: Sequence[int]) -> tuple[int, ...]:
    if not return_lags:
        raise ValueError("return_lags must contain at least one lag")
    lags: list[int] = []
    for lag in return_lags:
        if isinstance(lag, bool) or not isinstance(lag, (int, np.integer)) or int(lag) < 1:
            raise ValueError("return_lags must contain positive integers")
        lags.append(int(lag))
    if len(set(lags)) != len(lags):
        raise ValueError("return_lags must not contain duplicates")
    return tuple(sorted(lags))


def _require_aware_utc(series: pd.Series) -> pd.Series:
    parsed = pd.to_datetime(series)
    if getattr(parsed.dt, "tz", None) is None:
        raise ValueError("timestamp_utc must be timezone-aware UTC")
    return parsed.dt.tz_convert("UTC")


def _validate_bars(bars: pd.DataFrame) -> pd.DataFrame:
    missing = [column for column in REQUIRED_BAR_COLUMNS if column not in bars.columns]
    if missing:
        raise ValueError(f"bars are missing columns: {missing}")
    if bars.empty:
        raise ValueError("bars must not be empty")

    frame = bars.copy()
    frame["timestamp_utc"] = _require_aware_utc(frame["timestamp_utc"])

    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="raise").astype(float)
        if not np.isfinite(frame[column].to_numpy()).all():
            raise ValueError(f"{column} contains non-finite values")
    if (frame[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("OHLC prices must be positive")
    if (frame["volume"] < 0).any():
        raise ValueError("volume must be non-negative")
    if not frame["timestamp_utc"].is_unique:
        raise ValueError("bars contain duplicate timestamps")
    return frame.sort_values("timestamp_utc").reset_index(drop=True)


def _rsi_wilder(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    zero_loss = (avg_loss == 0) & avg_gain.notna()
    rsi = rsi.mask(zero_loss & (avg_gain > 0), 100.0)
    rsi = rsi.mask(zero_loss & (avg_gain == 0), 50.0)
    return rsi


def compute_market_features(
    bars: pd.DataFrame,
    *,
    coin: str | None = None,
    freq: str = "1h",
    return_lags: Sequence[int] = RETURN_LAGS,
    drop_incomplete: bool = True,
) -> pd.DataFrame:
    """Compute setting-A market features and next-bar targets from OHLCV bars."""
    delta = bar_delta(freq)
    del delta  # validates the configured frequency before building the grid
    frame = _validate_bars(bars)
    lags = _normalize_return_lags(return_lags)
    feature_columns = market_feature_columns(lags)

    if coin is not None:
        frame["coin"] = coin
    coin_column = ["coin"] if "coin" in frame.columns else []

    # Put data on a continuous configured-frequency grid so gaps do not silently
    # shorten lags or targets.
    grid = pd.date_range(frame["timestamp_utc"].min(), frame["timestamp_utc"].max(), freq=freq)
    frame = frame.set_index("timestamp_utc").reindex(grid)
    frame.index.name = "timestamp_utc"
    frame = frame.reset_index()

    close = frame["close"]
    log_return = np.log(close / close.shift(1))
    for lag in lags:
        frame[f"return_lag_{lag}"] = log_return.shift(lag - 1)

    vol_window = bars_for_hours(24, freq)
    frame["volatility_24h"] = log_return.rolling(window=vol_window, min_periods=vol_window).std(ddof=0)
    # RSI/EMA/MACD periods below are bar counts (14 bars, 12/26 bars, 9 bars).
    frame["rsi_14"] = _rsi_wilder(close, period=14)

    ema_fast = close.ewm(span=12, adjust=False, min_periods=12).mean()
    ema_slow = close.ewm(span=26, adjust=False, min_periods=26).mean()
    macd = ema_fast - ema_slow
    macd_signal = macd.ewm(span=9, adjust=False, min_periods=9).mean()
    frame["macd"] = macd
    frame["macd_signal"] = macd_signal
    frame["macd_hist"] = macd - macd_signal

    previous_volume = frame["volume"].shift(1)
    denominator = previous_volume.where(previous_volume != 0)
    frame["volume_change"] = ((frame["volume"] - previous_volume) / denominator).replace(
        [np.inf, -np.inf], np.nan
    )

    hours = frame["timestamp_utc"].dt.hour.to_numpy(dtype=float)
    day_of_week = frame["timestamp_utc"].dt.dayofweek.to_numpy(dtype=float)
    frame["hour_sin"] = np.sin(2.0 * np.pi * hours / 24.0)
    frame["hour_cos"] = np.cos(2.0 * np.pi * hours / 24.0)
    frame["day_of_week_sin"] = np.sin(2.0 * np.pi * day_of_week / 7.0)
    frame["day_of_week_cos"] = np.cos(2.0 * np.pi * day_of_week / 7.0)

    frame["target_return"] = log_return.shift(-1)
    direction = pd.Series(pd.NA, index=frame.index, dtype="Int64")
    has_target = frame["target_return"].notna()
    direction.loc[has_target] = (frame.loc[has_target, "target_return"] > 0).astype(int)
    frame["target_direction"] = direction

    if drop_incomplete:
        subset = ["open", "high", "low", "close", "volume", *feature_columns]
        frame = frame.dropna(subset=subset).reset_index(drop=True)

    output_columns = [
        "timestamp_utc",
        *coin_column,
        "open",
        "high",
        "low",
        "close",
        "volume",
        *feature_columns,
        "target_return",
        "target_direction",
    ]
    return frame[output_columns]


def load_bars_from_raw(raw_dir: Path, coin: str, symbol: str, interval: str) -> pd.DataFrame:
    """Load stored raw klines for one coin into an OHLCV DataFrame."""
    records = read_raw_kline_records(raw_dir, coin)
    rows: list[dict[str, object]] = []
    for record in records:
        if record.get("symbol") != symbol or record.get("interval") != interval:
            continue
        kline = record["kline"]
        if not isinstance(kline, list) or len(kline) < 6:
            raise ValueError("stored kline is malformed")
        rows.append(
            {
                "open_time_ms": int(kline[0]),
                "open": float(kline[1]),
                "high": float(kline[2]),
                "low": float(kline[3]),
                "close": float(kline[4]),
                "volume": float(kline[5]),
            }
        )
    if not rows:
        return pd.DataFrame(columns=list(REQUIRED_BAR_COLUMNS))
    frame = pd.DataFrame(rows)
    frame["timestamp_utc"] = pd.to_datetime(frame["open_time_ms"], unit="ms", utc=True)
    frame = frame[list(REQUIRED_BAR_COLUMNS)]
    frame = frame.sort_values("timestamp_utc").drop_duplicates("timestamp_utc", keep="last")
    return frame.reset_index(drop=True)


def write_market_features(features: pd.DataFrame, path: Path) -> None:
    """Write the market feature table as Parquet."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    features.to_parquet(path, index=False)
