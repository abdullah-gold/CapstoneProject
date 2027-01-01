"""Column definitions for model input settings A, B and C."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from .market_features import RETURN_LAGS, market_feature_columns

SETTING_COLUMNS_STREAM_C = (
    "S_news",
    "dS_news",
    "D_news",
    "A_news",
    "missing_news",
    "S_crowd",
    "dS_crowd",
    "D_crowd",
    "A_crowd",
    "missing_crowd",
)
SETTING_COLUMNS_INTERACTIONS = (
    "S_news_x_bull",
    "S_news_x_bear",
    "S_news_x_high_vol",
    "S_crowd_x_bull",
    "S_crowd_x_bear",
    "S_crowd_x_high_vol",
)


def validate_setting(setting: str) -> str:
    if setting not in {"A", "B", "C"}:
        raise ValueError("setting must be one of 'A', 'B', 'C'")
    return setting


def setting_feature_columns(
    setting: str,
    *,
    return_lags: Sequence[int] = RETURN_LAGS,
    include_influencer: bool = True,
) -> tuple[str, ...]:
    """Return the ordered model feature columns for a setting."""
    validate_setting(setting)
    market = market_feature_columns(return_lags)
    if setting == "A":
        return market
    plain = ("S_plain_news", "S_plain_crowd")
    if setting == "B":
        return market + plain
    columns: list[str] = list(market) + list(SETTING_COLUMNS_STREAM_C)
    if include_influencer:
        columns.append("I_influencer")
    columns.append("regime")
    columns.extend(SETTING_COLUMNS_INTERACTIONS)
    return tuple(columns)


def select_setting_features(
    table: pd.DataFrame,
    setting: str,
    *,
    return_lags: Sequence[int] = RETURN_LAGS,
    include_influencer: bool = True,
) -> pd.DataFrame:
    """Select setting columns from a feature table and validate they exist."""
    columns = setting_feature_columns(
        setting,
        return_lags=return_lags,
        include_influencer=include_influencer,
    )
    missing = [column for column in columns if column not in table.columns]
    if missing:
        raise ValueError(f"feature table is missing setting {setting} columns: {missing}")
    return table[list(columns)].copy()
