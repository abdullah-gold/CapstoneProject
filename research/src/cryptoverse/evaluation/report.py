"""Phase 5 report generation from saved walk-forward artifacts."""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .dm_test import diebold_mariano, holm_correction
from .experiment import (
    ABLATION_METRICS_FILENAME,
    BACKTEST_FILENAME,
    FEATURE_IMPORTANCE_FILENAME,
    METADATA_FILENAME,
    aggregate_metrics,
)
from .intervals import (
    INTERVAL_AGGREGATE_CSV_FILENAME,
    INTERVAL_AGGREGATE_FILENAME,
    INTERVAL_METRICS_FILENAME,
    INTERVAL_PREDICTIONS_FILENAME,
    aggregate_interval_metrics,
)

DM_FILENAME = "diebold_mariano.parquet"
REPORT_FILENAME = "report.md"
REPORT_JSON_FILENAME = "report.json"


def _fmt(value: Any, digits: int = 6) -> str:
    if value is None:
        return "null"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if not np.isfinite(number):
        return "null"
    if number == int(number) and abs(number) < 1e6:
        return str(int(number))
    return f"{number:.{digits}f}"


def _markdown_table(frame: pd.DataFrame, columns: list[str] | None = None) -> str:
    if frame.empty:
        return "_No rows._"
    selected = frame[columns] if columns is not None else frame
    headers = [str(column) for column in selected.columns]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in selected.itertuples(index=False):
        values = []
        for value in row:
            if isinstance(value, (float, np.floating)):
                values.append(_fmt(value))
            else:
                values.append("null" if value is None else str(value))
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def _mean_std_column(frame: pd.DataFrame, base: str, digits: int = 6) -> pd.Series:
    mean = pd.to_numeric(frame[f"{base}_mean"], errors="coerce")
    std = pd.to_numeric(frame[f"{base}_std"], errors="coerce")
    return mean.map(lambda value: _fmt(value, digits)) + " ± " + std.map(lambda value: _fmt(value, digits))


def _metric_table(aggregate: pd.DataFrame, segment: str) -> pd.DataFrame:
    subset = aggregate[aggregate["segment"] == segment].copy()
    if subset.empty:
        return pd.DataFrame()
    display = pd.DataFrame(
        {
            "coin": subset["coin"].to_numpy(),
            "setting": subset["setting"].to_numpy(),
            "model": subset["model"].to_numpy(),
            "seeds": subset["n_seeds"].to_numpy(),
            "n": _mean_std_column(subset, "n").to_numpy(),
            "MAE": _mean_std_column(subset, "mae").to_numpy(),
            "RMSE": _mean_std_column(subset, "rmse").to_numpy(),
            "SMAPE": _mean_std_column(subset, "smape", 3).to_numpy(),
            "DirAcc": _mean_std_column(subset, "directional_accuracy", 4).to_numpy(),
        }
    )
    return display.sort_values(["coin", "setting", "model"]).reset_index(drop=True)


def compute_diebold_mariano(predictions: pd.DataFrame, *, h: int = 1) -> pd.DataFrame:
    """Pairwise HLN-corrected DM tests within each coin/setting run."""
    columns = [
        "coin",
        "setting",
        "model_1",
        "model_2",
        "loss",
        "h",
        "n",
        "statistic",
        "p_value",
        "p_value_holm",
        "mean_loss_diff",
        "reject_05",
    ]
    if predictions.empty:
        return pd.DataFrame(columns=columns)
    forecasts = (
        predictions.groupby(["coin", "setting", "model", "timestamp_utc"], as_index=False)[
            "y_hat_return"
        ]
        .mean()
    )
    truth = (
        predictions.groupby(["coin", "setting", "timestamp_utc"], as_index=False)["y_true_return"]
        .mean()
    )
    rows: list[dict[str, Any]] = []
    for (coin, setting), group in forecasts.groupby(["coin", "setting"], sort=True):
        models = sorted(group["model"].unique())
        if len(models) < 2:
            continue
        truth_group = truth[(truth["coin"] == coin) & (truth["setting"] == setting)]
        pivots = {}
        for model in models:
            model_frame = group[group["model"] == model][["timestamp_utc", "y_hat_return"]]
            merged = truth_group.merge(model_frame, on="timestamp_utc", how="inner")
            pivots[model] = merged.set_index("timestamp_utc").sort_index()
        for model_1, model_2 in itertools.combinations(models, 2):
            aligned = pivots[model_1][["y_true_return", "y_hat_return"]].join(
                pivots[model_2][["y_hat_return"]],
                how="inner",
                lsuffix="_1",
                rsuffix="_2",
            )
            if len(aligned) <= 2 * h:
                continue
            actual = aligned["y_true_return"].to_numpy(dtype=float)
            error_1 = aligned["y_hat_return_1"].to_numpy(dtype=float) - actual
            error_2 = aligned["y_hat_return_2"].to_numpy(dtype=float) - actual
            for loss in ("squared", "absolute"):
                result = diebold_mariano(error_1, error_2, loss=loss, h=h)
                rows.append(
                    {
                        "coin": coin,
                        "setting": setting,
                        "model_1": model_1,
                        "model_2": model_2,
                        "loss": loss,
                        "h": h,
                        "n": result.n,
                        "statistic": result.statistic,
                        "p_value": result.p_value,
                        "mean_loss_diff": result.mean_loss_diff,
                        "p_value_holm": np.nan,
                        "reject_05": False,
                    }
                )
    frame = pd.DataFrame(rows, columns=columns)
    if frame.empty:
        return frame
    # Holm adjustment is applied across every comparison run for each loss
    # function (all coins, settings and model pairs share one correction family).
    for _, group in frame.groupby(["loss"], sort=False):
        adjusted = holm_correction(group["p_value"].tolist())
        frame.loc[group.index, "p_value_holm"] = adjusted
        frame.loc[group.index, "reject_05"] = [value < 0.05 for value in adjusted]
    return frame.sort_values(["coin", "setting", "loss", "p_value"]).reset_index(drop=True)


def _bot_filter_summary(metadata: dict[str, Any]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for result in metadata.get("results", []):
        coin = result.get("coin")
        for fold in result.get("details", {}).get("folds", []):
            stats = fold.get("bot_stats")
            if not isinstance(stats, dict):
                continue
            key = (str(coin), int(fold.get("fold", -1)))
            if key in seen:
                continue
            seen.add(key)
            selected = stats.get("selected_bot_model")
            model_metrics = stats.get("bot_metrics", {}).get(selected, {})
            shares = stats.get("shares", {})
            summary = stats.get("filter_summary", {})
            rows.append(
                {
                    "coin": coin,
                    "fold": int(fold.get("fold", -1)),
                    "selected_bot_model": selected,
                    "precision": model_metrics.get("precision"),
                    "recall": model_metrics.get("recall"),
                    "f1": model_metrics.get("f1"),
                    "accuracy": model_metrics.get("accuracy"),
                    "roc_auc": model_metrics.get("roc_auc"),
                    "posts": summary.get("posts"),
                    "hard_filtered": summary.get("hard_filtered"),
                    "duplicate_posts": summary.get("duplicate_posts"),
                    "bot_flagged": summary.get("bot_flagged"),
                    "share_hard_filtered": shares.get("hard_filtered"),
                    "share_duplicate_posts": shares.get("duplicate_posts"),
                    "share_bot_flagged": shares.get("bot_flagged"),
                    "share_removed_hard_or_bot": shares.get("removed_hard_or_bot"),
                    "share_zero_credibility_weight": shares.get("zero_credibility_weight"),
                }
            )
    return pd.DataFrame(rows).sort_values(["coin", "fold"]).reset_index(drop=True) if rows else pd.DataFrame()


def run_report(run_dir: Path) -> Path:
    """Generate report.md, report.json and report tables for one saved run."""
    run_dir = Path(run_dir)
    metrics_path = run_dir / "metrics.parquet"
    if not metrics_path.exists():
        raise FileNotFoundError(f"metrics not found: {metrics_path}; run the train stage first")
    metric_frame = pd.read_parquet(metrics_path)
    metadata_path = run_dir / METADATA_FILENAME
    metadata: dict[str, Any] = (
        json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {}
    )
    config_snapshot = metadata.get("config_snapshot", {})
    raw_dir = str(config_snapshot.get("data", {}).get("raw_dir", ""))
    synthetic = "demo" in raw_dir.lower() or "demo" in str(run_dir).lower()
    default_slippage = float(config_snapshot.get("backtest", {}).get("default_slippage", 0.0005))
    aggregate = aggregate_metrics(metric_frame)
    aggregate.to_parquet(run_dir / "aggregate_metrics.parquet", index=False)
    aggregate.to_csv(run_dir / "aggregate_metrics.csv", index=False)

    interval_summary = pd.DataFrame()
    interval_metrics_path = run_dir / INTERVAL_METRICS_FILENAME
    if interval_metrics_path.exists():
        interval_metric_frame = pd.read_parquet(interval_metrics_path)
        if not interval_metric_frame.empty:
            interval_summary = aggregate_interval_metrics(interval_metric_frame)
            interval_summary.to_parquet(run_dir / INTERVAL_AGGREGATE_FILENAME, index=False)
            interval_summary.to_csv(run_dir / INTERVAL_AGGREGATE_CSV_FILENAME, index=False)

    predictions_path = run_dir / "predictions.parquet"
    dm = (
        compute_diebold_mariano(pd.read_parquet(predictions_path))
        if predictions_path.exists()
        else pd.DataFrame()
    )
    dm.to_parquet(run_dir / DM_FILENAME, index=False)
    dm.to_csv(run_dir / "diebold_mariano.csv", index=False)

    backtest_path = run_dir / BACKTEST_FILENAME
    backtest_summary = pd.DataFrame()
    if backtest_path.exists():
        backtest_frame = pd.read_parquet(backtest_path)
        if not backtest_frame.empty:
            numeric = [
                "net_return",
                "gross_return",
                "sharpe",
                "max_drawdown",
                "win_rate",
                "trade_count",
                "buy_hold_return",
                "threshold",
            ]
            backtest_summary = (
                backtest_frame.groupby(["coin", "setting", "model", "slippage"], as_index=False)
                .agg(
                    seeds=("seed", "nunique"),
                    **{f"{column}_mean": (column, "mean") for column in numeric},
                )
                .sort_values(["coin", "setting", "model", "slippage"])
                .reset_index(drop=True)
            )
            backtest_summary.to_parquet(run_dir / "backtest_summary.parquet", index=False)
            backtest_summary.to_csv(run_dir / "backtest_summary.csv", index=False)

    feature_importance_summary = pd.DataFrame()
    importance_path = run_dir / FEATURE_IMPORTANCE_FILENAME
    if importance_path.exists():
        importance = pd.read_parquet(importance_path)
        if not importance.empty:
            feature_importance_summary = (
                importance.groupby(["coin", "setting", "model", "feature"], as_index=False)
                .agg(
                    gain_importance=("gain_importance", "mean"),
                    shap_mean_abs=("shap_mean_abs", "mean"),
                )
                .sort_values(["coin", "setting", "model", "gain_importance"], ascending=[True, True, True, False])
                .reset_index(drop=True)
            )
            feature_importance_summary.to_parquet(
                run_dir / "feature_importance_summary.parquet", index=False
            )
            feature_importance_summary.to_csv(
                run_dir / "feature_importance_summary.csv", index=False
            )

    ablation_summary = pd.DataFrame()
    ablation_path = run_dir / ABLATION_METRICS_FILENAME
    if ablation_path.exists():
        ablation_metrics = pd.read_parquet(ablation_path)
        if not ablation_metrics.empty:
            ablation_summary = aggregate_metrics(ablation_metrics)
            ablation_summary.to_parquet(run_dir / "ablation_aggregate.parquet", index=False)
            ablation_summary.to_csv(run_dir / "ablation_aggregate.csv", index=False)

    bot_summary = _bot_filter_summary(metadata)
    if not bot_summary.empty:
        bot_summary.to_parquet(run_dir / "bot_filter_summary.parquet", index=False)
        bot_summary.to_csv(run_dir / "bot_filter_summary.csv", index=False)

    lines: list[str] = [f"# CryptoVerse evaluation report — `{run_dir.name}`", ""]
    if synthetic:
        lines.extend(
            [
                "> **SYNTHETIC DEMO RUN — NOT RESEARCH EVIDENCE.**",
                "> This run used the clearly labelled synthetic demo dataset under `data/demo/`",
                "> generated by `scripts/generate_demo_data.py` for pipeline verification only.",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "> Pipeline evaluation output only; see `docs/decisions.md` for current data blockers",
                "> (approved social/news feeds, hand labels and FinBERT scores).",
                "",
            ]
        )
    lines.extend(
        [
            f"- Run id: `{metadata.get('run_id', run_dir.name)}`",
            f"- Created (UTC): `{metadata.get('created_at_utc', 'unknown')}`",
            f"- Git commit: `{metadata.get('git_hash', 'unknown')}` (dirty={metadata.get('git_dirty')})",
            f"- Base seed: `{metadata.get('seed', 'unknown')}`",
            f"- Coins: `{', '.join(metadata.get('coins', []))}`",
            f"- Models requested: `{', '.join(metadata.get('models', []))}`",
            f"- Settings requested: `{', '.join(metadata.get('settings', []))}`",
            "",
            "## Skipped combinations",
            "",
        ]
    )
    skipped = metadata.get("skipped", [])
    if skipped:
        lines.append(
            _markdown_table(
                pd.DataFrame(skipped),
                ["coin", "model", "setting", "reason"],
            )
        )
    else:
        lines.append("No combinations were skipped.")
    asset_universe = metadata.get("asset_universe", {})
    delisted_coins = asset_universe.get("delisted_coins")
    if delisted_coins is None:
        delisted_coins = config_snapshot.get("data", {}).get("delisted_coins", [])
    data_limitations = metadata.get("data_limitations", {})
    engagement_limitations = data_limitations.get("engagement_snapshots", {})
    delisted_display = ", ".join(delisted_coins) if delisted_coins else "none supplied"
    influencer_enabled = data_limitations.get(
        "influencer_stream_enabled",
        config_snapshot.get("sources", {}).get("influencer", {}).get("enabled", False),
    )
    influencer_note = (
        "enabled"
        if influencer_enabled
        else "disabled; CredSent drops the I_influencer feature for this run"
    )
    lines.extend(
        [
            "",
            "## Data limitations and asset universe",
            "",
            f"- Delisted assets recorded (not dropped): `{delisted_display}`",
            f"- Influencer stream: {influencer_note}",
        ]
    )
    if engagement_limitations.get("evaluated"):
        lines.extend(
            [
                f"- Engagement snapshot limitation: {engagement_limitations.get('rule', 'factor 1 fallback')}",
                f"- Post rows checked across coin/folds: `{engagement_limitations.get('total_post_rows_checked', 0)}`; "
                f"fallback-to-1 rows: `{engagement_limitations.get('fallback_to_one_total', 0)}` "
                f"(share `{_fmt(engagement_limitations.get('fallback_share', 0.0), 4)}`)",
            ]
        )
    else:
        lines.append("- Engagement snapshot limitation: no settings B/C post rows were evaluated in this run.")
    tuning = metadata.get("tuning", {})
    filter_tuning = tuning.get("filter_thresholds", {})
    influencer_tuning = tuning.get("influencer", {})
    filtering_config = config_snapshot.get("filtering", {})
    configured_taus = (
        filtering_config.get("tau_age_days"),
        filtering_config.get("tau_followers"),
        filtering_config.get("tau_karma"),
    )
    lines.extend(["", "## Tuning provenance", ""])
    filter_folds = [
        item for item in filter_tuning.get("folds", []) if isinstance(item, dict)
    ]
    tuned_filter_folds = [
        item for item in filter_folds if isinstance(item.get("selected"), dict)
    ]
    if filter_tuning.get("evaluated") and tuned_filter_folds:
        selections: dict[tuple[Any, ...], int] = {}
        theta_value = filtering_config.get("duplicate_cosine_threshold")
        theta_reason = "kept fixed"
        for item in tuned_filter_folds:
            selected = item.get("selected", {})
            key = (
                selected.get("tau_age_days"),
                selected.get("tau_followers"),
                selected.get("tau_karma"),
            )
            selections[key] = selections.get(key, 0) + 1
            theta = item.get("theta", {})
            if theta.get("value") is not None:
                theta_value = theta["value"]
            if theta.get("reason"):
                theta_reason = theta["reason"]
        selection_text = "; ".join(
            f"age={key[0]}, followers={key[1]}, karma={key[2]} ({count} coin/folds)"
            for key, count in sorted(selections.items(), key=lambda item: str(item[0]))
        )
        lines.append(
            "- Hard-filter thresholds (tuned on training-fold labels): "
            f"{selection_text}. Configured starting values: `{configured_taus}`."
        )
        if len(tuned_filter_folds) != len(filter_folds):
            skipped_folds = len(filter_folds) - len(tuned_filter_folds)
            lines.append(
                f"- Hard-filter threshold tuning had no selection for {skipped_folds} "
                f"coin/fold(s); configured values were kept there."
            )
        lines.append(
            f"- Duplicate threshold theta: `{theta_value}` ({theta_reason})."
        )
    else:
        if filter_tuning.get("evaluated"):
            reasons = sorted(
                {
                    str(item.get("reason"))
                    for item in filter_folds
                    if item.get("reason")
                }
            )
            reason_text = f" ({'; '.join(reasons)})" if reasons else ""
            lines.append(
                "- Hard-filter thresholds: tuning was disabled or produced no selection"
                f"{reason_text}; configured values `{configured_taus}` kept."
            )
        else:
            lines.append(
                "- Hard-filter thresholds: no labelled settings B/C folds were evaluated; "
                f"configured values `{configured_taus}` kept."
            )
        theta_value = filtering_config.get("duplicate_cosine_threshold")
        lines.append(
            f"- Duplicate threshold theta: `{theta_value}` (kept fixed; "
            "no duplicate-pair annotation exists)."
        )
    influencer_folds = [
        item for item in influencer_tuning.get("folds", []) if isinstance(item, dict)
    ]
    selected_influencer_folds = [
        item for item in influencer_folds if isinstance(item.get("selected"), dict)
    ]
    if influencer_tuning.get("evaluated") and selected_influencer_folds:
        influencer_selections: dict[tuple[Any, Any], int] = {}
        for item in selected_influencer_folds:
            selected = item.get("selected", {})
            key = (
                selected.get("response_horizon_hours"),
                selected.get("decay_tau_hours"),
            )
            influencer_selections[key] = influencer_selections.get(key, 0) + 1
        influencer_text = "; ".join(
            f"h={key[0]}, tau={key[1]} ({count} coin/folds)"
            for key, count in sorted(influencer_selections.items(), key=lambda item: str(item[0]))
        )
        lines.append(
            "- Influencer h/tau (tuned on validation slice inside each training fold): "
            f"{influencer_text}."
        )
        fallback_folds = [
            item for item in selected_influencer_folds if item.get("tuned") is False
        ]
        if fallback_folds:
            reasons = sorted(
                {
                    str(item.get("reason"))
                    for item in fallback_folds
                    if item.get("reason")
                }
            )
            reason_text = f": {'; '.join(reasons)}" if reasons else ""
            lines.append(
                f"- Influencer h/tau fell back to configured values for "
                f"{len(fallback_folds)} coin/fold(s){reason_text}."
            )
    elif influencer_enabled:
        lines.append(
            "- Influencer h/tau: stream enabled but no fold validation tuning payload was recorded."
        )
    else:
        influencer_config = config_snapshot.get("influencer", {})
        lines.append(
            "- Influencer h/tau: stream disabled; configured values "
            f"`h={influencer_config.get('response_horizon_hours')}, "
            f"tau={influencer_config.get('decay_tau_hours')}` kept."
        )
    lines.extend(["", "## Forecast metrics (mean ± std over seeds)", ""])
    overall = _metric_table(aggregate, "overall")
    lines.extend(["### Overall", "", _markdown_table(overall), ""])
    for regime in ("bull", "bear", "high-vol"):
        regime_table = _metric_table(aggregate, regime)
        lines.extend([f"### Regime: {regime}", "", _markdown_table(regime_table), ""])
    if not interval_summary.empty:
        interval_target = metadata.get("intervals", {}).get(
            "target_coverage",
            config_snapshot.get("intervals", {}).get("coverage"),
        )
        interval_display = pd.DataFrame(
            {
                "coin": interval_summary["coin"].to_numpy(),
                "setting": interval_summary["setting"].to_numpy(),
                "model": interval_summary["model"].to_numpy(),
                "segment": interval_summary["segment"].to_numpy(),
                "seeds": interval_summary["n_seeds"].to_numpy(),
                "n": _mean_std_column(interval_summary, "n").to_numpy(),
                "Coverage": _mean_std_column(interval_summary, "coverage", 4).to_numpy(),
                "Mean width": _mean_std_column(interval_summary, "mean_width", 6).to_numpy(),
            }
        )
        lines.extend(
            [
                "## Prediction intervals (split conformal)",
                "",
                f"Target coverage: `{_fmt(interval_target, 2)}`. Empirical coverage and mean "
                "interval width across seeds (overall and per regime); calibration and tuning "
                "use separate temporal slices inside each training fold.",
                "",
                _markdown_table(interval_display),
                "",
                "Full tables: `interval_predictions.parquet`, `interval_metrics.parquet`, "
                "`interval_aggregate.csv`.",
                "",
            ]
        )
    if not backtest_summary.empty:
        default_rows = backtest_summary[
            np.isclose(backtest_summary["slippage"].astype(float), default_slippage)
        ]
        if default_rows.empty:
            default_rows = backtest_summary
        display = default_rows.copy()
        if "net_return_mean" in display.columns:
            display["net_return"] = display["net_return_mean"].map(lambda value: _fmt(value))
            display["sharpe"] = display["sharpe_mean"].map(lambda value: _fmt(value, 3))
            display["max_drawdown"] = display["max_drawdown_mean"].map(lambda value: _fmt(value))
            display["win_rate"] = display["win_rate_mean"].map(lambda value: _fmt(value, 3))
            display["trade_count"] = display["trade_count_mean"].map(lambda value: _fmt(value, 2))
            display["buy_hold"] = display["buy_hold_return_mean"].map(lambda value: _fmt(value))
            display["threshold"] = display["threshold_mean"].map(lambda value: _fmt(value, 2))
        lines.extend(
            [
                "## Backtest (long-or-flat, default slippage)",
                "",
                _markdown_table(
                    display,
                    [
                        "coin",
                        "setting",
                        "model",
                        "seeds",
                        "threshold",
                        "net_return",
                        "sharpe",
                        "max_drawdown",
                        "win_rate",
                        "trade_count",
                        "buy_hold",
                    ],
                ),
                "",
                "Full slippage sensitivity grid: `backtest_summary.csv` / `backtest.parquet`.",
                "",
            ]
        )
    if not dm.empty:
        significant = dm[dm["reject_05"].astype(bool)].copy()
        lines.extend(
            [
                "## Diebold-Mariano tests (HLN corrected, Holm adjusted)",
                "",
                f"Pairs tested: {len(dm)}; Holm-significant at 5%: {len(significant)}.",
                "",
            ]
        )
        if not significant.empty:
            significant["statistic"] = significant["statistic"].map(lambda value: _fmt(value, 3))
            significant["p_value"] = significant["p_value"].map(lambda value: _fmt(value, 4))
            significant["p_value_holm"] = significant["p_value_holm"].map(lambda value: _fmt(value, 4))
            lines.append(
                _markdown_table(
                    significant.head(30),
                    [
                        "coin",
                        "setting",
                        "model_1",
                        "model_2",
                        "loss",
                        "n",
                        "statistic",
                        "p_value",
                        "p_value_holm",
                    ],
                )
            )
            lines.append("")
        lines.append("Full table: `diebold_mariano.csv` / `diebold_mariano.parquet`.")
        lines.append("")
    if not ablation_summary.empty:
        ablation_overall = _metric_table(ablation_summary, "overall")
        lines.extend(
            [
                "## CredSent-XGB ablation (overall metrics)",
                "",
                _markdown_table(ablation_overall),
                "",
                "Per-regime ablation metrics: `ablation_aggregate.csv` / `ablation_aggregate.parquet`.",
                "",
            ]
        )
    elif metadata.get("ablations", {}).get("skipped"):
        lines.extend(
            [
                "## CredSent-XGB ablation",
                "",
                "Ablations skipped: "
                + "; ".join(
                    f"{item.get('coin')}: {item.get('reason')}"
                    for item in metadata["ablations"]["skipped"]
                ),
                "",
            ]
        )
    if not feature_importance_summary.empty:
        top = feature_importance_summary.groupby(["coin", "setting", "model", "feature"], as_index=False)[
            ["gain_importance", "shap_mean_abs"]
        ].mean()
        top = (
            top.sort_values(["coin", "setting", "model", "gain_importance"], ascending=[True, True, True, False])
            .groupby(["coin", "setting", "model"], as_index=False)
            .head(5)
        )
        lines.extend(
            [
                "## Feature importance (top 5 per model; gain + TreeSHAP mean |contribution|)",
                "",
                _markdown_table(top.head(40)),
                "",
                "Full table: `feature_importance_summary.csv`.",
                "",
            ]
        )
    if not bot_summary.empty:
        lines.extend(
            [
                "## Bot filter diagnostics",
                "",
                _markdown_table(
                    bot_summary[
                        [
                            "coin",
                            "fold",
                            "selected_bot_model",
                            "precision",
                            "recall",
                            "share_hard_filtered",
                            "share_bot_flagged",
                            "share_removed_hard_or_bot",
                        ]
                    ]
                ),
                "",
                "Full table: `bot_filter_summary.csv`.",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "## Bot filter diagnostics",
                "",
                "No fold-level bot diagnostics are present in this run because settings B/C were skipped.",
                "",
            ]
        )
    lines.extend(
        [
            "## Artifacts",
            "",
            "- `predictions.parquet`, `metrics.parquet`, `run_metadata.json` (from `train`)",
            "- `aggregate_metrics.csv/.parquet` (mean/std over seeds, all segments)",
            "- `backtest.parquet` and `backtest_summary.csv` (full slippage grid)",
            "- `diebold_mariano.csv/.parquet`",
            "- `feature_importance.parquet` / `feature_importance_summary.csv` (when XGBoost/CredSent-XGB ran)",
            "- `shap_values.parquet` (exact TreeSHAP values per test row for XGBoost models)",
            "- `ablation_metrics.parquet`, `ablation_aggregate.csv` (when `--ablations` ran)",
            "- `bot_filter_summary.csv` (when B/C sentiment inputs were available)",
        ]
    )
    if (run_dir / INTERVAL_PREDICTIONS_FILENAME).exists():
        lines.append(
            "- `interval_predictions.parquet`, `interval_metrics.parquet`, "
            "`interval_aggregate.csv` (split-conformal intervals)"
        )
    lines.append("")
    report_path = run_dir / REPORT_FILENAME
    report_path.write_text("\n".join(lines), encoding="utf-8")
    summary_json = {
        "run_id": metadata.get("run_id", run_dir.name),
        "synthetic_demo": bool(synthetic),
        "metrics_rows": int(len(metric_frame)),
        "aggregate_rows": int(len(aggregate)),
        "skipped": skipped,
        "dm_pairs": int(len(dm)),
        "dm_significant_holm_05": int(dm["reject_05"].sum()) if not dm.empty else 0,
        "has_ablation": bool(not ablation_summary.empty),
        "has_backtest": bool(not backtest_summary.empty),
        "has_feature_importance": bool(not feature_importance_summary.empty),
        "has_bot_diagnostics": bool(not bot_summary.empty),
        "has_intervals": bool(not interval_summary.empty),
        "delisted_coins": list(delisted_coins),
        "engagement_snapshot_limitation": engagement_limitations or None,
        "tuning": tuning or None,
        "artifacts": [
            name
            for name in (
                REPORT_FILENAME,
                "aggregate_metrics.csv",
                DM_FILENAME,
                BACKTEST_FILENAME,
                FEATURE_IMPORTANCE_FILENAME,
                ABLATION_METRICS_FILENAME,
                "shap_values.parquet",
                "bot_filter_summary.csv",
                INTERVAL_PREDICTIONS_FILENAME,
                INTERVAL_METRICS_FILENAME,
                INTERVAL_AGGREGATE_CSV_FILENAME,
            )
            if (run_dir / name).exists()
        ],
    }
    (run_dir / REPORT_JSON_FILENAME).write_text(
        json.dumps(summary_json, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report_path
