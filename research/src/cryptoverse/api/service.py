"""Read-only data access and saved-model inference for the research API."""

from __future__ import annotations

import json
import logging
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .. import __version__
from ..config import AppConfig, load_influencers, load_source_trust
from ..evaluation.experiment import BACKTEST_FILENAME, METADATA_FILENAME
from ..features.build_table import HOURLY_FEATURES_FILENAME
from ..features.market_features import MARKET_FEATURES_FILENAME
from ..features.settings_abc import encode_setting_features
from ..ingest.status import source_status_list, source_statuses
from ..utils.time import format_utc, utc_now

LOGGER = logging.getLogger(__name__)
RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
RESULT_FILE_PREFERENCE = (
    "aggregate_metrics.parquet",
    "evaluation_aggregate.parquet",
    "evaluation_summary.parquet",
    "metrics.parquet",
)


class ApiServiceError(Exception):
    """Base error for API service failures with a user-safe message."""


class DataUnavailableError(ApiServiceError):
    """Stored inputs required for a response have not been produced yet."""


class RunNotFoundError(ApiServiceError):
    """Requested experiment run does not exist."""


class PredictionUnavailableError(ApiServiceError):
    """No saved model artifact can serve the requested prediction."""


class InvalidRequestError(ApiServiceError):
    """Request parameters are invalid for the configured data."""


def _parse_utc_value(value: Any) -> datetime:
    if isinstance(value, pd.Timestamp):
        if value.tzinfo is None:
            value = value.tz_localize("UTC")
        return value.tz_convert("UTC").to_pydatetime()
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise InvalidRequestError("timestamps must be timezone-aware")
        return value.astimezone(UTC)
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InvalidRequestError("timestamps must be timezone-aware")
    return parsed.astimezone(UTC)


def _sanitize(value: Any) -> Any:
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.tz_convert("UTC").to_pydatetime() if value.tzinfo else value.tz_localize("UTC").to_pydatetime()
    if isinstance(value, datetime):
        return value.astimezone(UTC)
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _sanitize(item) for key, item in value.items()}
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def _sanitize_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    records = frame.to_dict("records")
    return [{str(key): _sanitize(value) for key, value in record.items()} for record in records]


def _file_mtime(path: Path) -> datetime:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)


class ApiDataService:
    """Serve stored research outputs without training or mutating files."""

    def __init__(self, config: AppConfig, base_dir: Path | str) -> None:
        self.config = config
        self.base_dir = Path(base_dir)
        self.processed_dir = self.base_dir / config.data.processed_dir
        self.results_dir = self.base_dir / config.data.results_dir
        self.service_version = f"cryptoverse-research-{__version__}"
        self.demo_processed = "demo" in str(self.processed_dir).lower()
        self.demo_results = "demo" in str(self.results_dir).lower()

    # ------------------------------------------------------------------ meta
    def _meta(
        self,
        *,
        model_version: str | None = None,
        last_updated: datetime | None = None,
    ) -> dict[str, Any]:
        return {
            "model_version": model_version or self.service_version,
            "last_updated": last_updated or utc_now(),
        }

    def error_payload(self, detail: Any) -> dict[str, Any]:
        return {"detail": detail, **self._meta()}

    def _latest_processed_mtime(self) -> datetime | None:
        if not self.processed_dir.exists():
            return None
        times = [
            _file_mtime(path)
            for path in self.processed_dir.iterdir()
            if path.is_file() and path.suffix in {".parquet", ".json", ".csv"}
        ]
        return max(times) if times else None

    def _run_model_version(self, metadata: dict[str, Any]) -> str:
        git_hash = str(metadata.get("git_hash", "")).strip()
        if git_hash and git_hash != "unknown":
            return f"{self.service_version}+{git_hash[:12]}"
        return self.service_version

    # ---------------------------------------------------------------- health
    def _safe_trust_config(self):
        try:
            return load_source_trust(self.base_dir / self.config.trust_file)
        except Exception as exc:  # health must stay available even with missing/bad files
            LOGGER.warning("source trust config unavailable for health status: %s", exc)
            return None

    def _safe_influencer_config(self):
        try:
            return load_influencers(self.base_dir / self.config.influencers_file)
        except Exception as exc:  # health must stay available even with missing/bad files
            LOGGER.warning("influencer list config unavailable for health status: %s", exc)
            return None

    def health(self) -> dict[str, Any]:
        statuses = source_statuses(
            self.config,
            trust_config=self._safe_trust_config(),
            influencer_config=self._safe_influencer_config(),
        )
        return {
            **self._meta(last_updated=utc_now()),
            "status": "ok",
            "service": self.config.project.name,
            "version": __version__,
            "sources": source_status_list(statuses),
        }

    # ----------------------------------------------------------------- coins
    def coins(self, *, limit: int, offset: int) -> dict[str, Any]:
        coins = list(self.config.data.coins)
        market_path = self.processed_dir / MARKET_FEATURES_FILENAME
        hourly_path = self.processed_dir / HOURLY_FEATURES_FILENAME
        market_coins: set[str] = set()
        hourly_coins: set[str] = set()
        if market_path.exists():
            market = pd.read_parquet(market_path, columns=["coin"])
            market_coins = set(market["coin"].astype(str))
        if hourly_path.exists():
            hourly = pd.read_parquet(hourly_path, columns=["coin"])
            hourly_coins = set(hourly["coin"].astype(str))
        items = [
            {
                "coin": coin,
                "has_market_features": coin in market_coins,
                "has_hourly_features": coin in hourly_coins,
            }
            for coin in coins
        ]
        total = len(items)
        page = items[offset : offset + limit]
        return {
            **self._meta(last_updated=self._latest_processed_mtime()),
            "items": page,
            "total": total,
            "limit": limit,
            "offset": offset,
            "synthetic_demo": self.demo_processed,
        }

    # ---------------------------------------------------------------- prices
    def _validate_coin(self, coin: str) -> str:
        if coin not in self.config.data.coins:
            raise InvalidRequestError(
                f"unknown coin {coin!r}; configured coins are {', '.join(self.config.data.coins)}"
            )
        return coin

    @staticmethod
    def _validate_range(start: datetime | None, end: datetime | None) -> None:
        if start is not None and end is not None and end < start:
            raise InvalidRequestError("end must be greater than or equal to start")

    def _filter_times(
        self,
        frame: pd.DataFrame,
        start: datetime | None,
        end: datetime | None,
    ) -> pd.DataFrame:
        if frame.empty:
            return frame
        if "timestamp_utc" not in frame.columns:
            raise DataUnavailableError("stored table is missing timestamp_utc")
        frame = frame.copy()
        frame["timestamp_utc"] = pd.to_datetime(frame["timestamp_utc"], utc=True)
        if start is not None:
            frame = frame[frame["timestamp_utc"] >= pd.Timestamp(start)]
        if end is not None:
            frame = frame[frame["timestamp_utc"] <= pd.Timestamp(end)]
        return frame.sort_values("timestamp_utc").reset_index(drop=True)

    def prices(
        self,
        coin: str,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        offset: int,
    ) -> dict[str, Any]:
        coin = self._validate_coin(coin)
        self._validate_range(start, end)
        path = self.processed_dir / MARKET_FEATURES_FILENAME
        if not path.exists():
            raise DataUnavailableError(
                f"{MARKET_FEATURES_FILENAME} not available; run the features or ingest stage first"
            )
        frame = pd.read_parquet(path)
        required = {"coin", "timestamp_utc", "open", "high", "low", "close", "volume"}
        missing = required - set(frame.columns)
        if missing:
            raise DataUnavailableError(f"market features are missing columns: {sorted(missing)}")
        frame = frame[frame["coin"].astype(str) == coin]
        frame = self._filter_times(frame, start, end)
        total = len(frame)
        page = frame.iloc[offset : offset + limit]
        return {
            **self._meta(last_updated=_file_mtime(path)),
            "coin": coin,
            "start": start,
            "end": end,
            "items": _sanitize_records(page[["coin", "timestamp_utc", "open", "high", "low", "close", "volume"]]),
            "total": total,
            "limit": limit,
            "offset": offset,
            "source": MARKET_FEATURES_FILENAME,
            "synthetic_demo": self.demo_processed,
        }

    # ------------------------------------------------------------- sentiment
    def sentiment(
        self,
        coin: str,
        stream: str,
        *,
        start: datetime | None,
        end: datetime | None,
        limit: int,
        offset: int,
    ) -> dict[str, Any]:
        coin = self._validate_coin(coin)
        self._validate_range(start, end)
        if stream not in {"news", "crowd", "influencer"}:
            raise InvalidRequestError("stream must be one of: news, crowd, influencer")
        path = self.processed_dir / HOURLY_FEATURES_FILENAME
        if not path.exists():
            raise DataUnavailableError(
                f"{HOURLY_FEATURES_FILENAME} not available; run filter, sentiment and features first"
            )
        frame = pd.read_parquet(path)
        frame = frame[frame["coin"].astype(str) == coin]
        frame = self._filter_times(frame, start, end)
        if stream == "influencer":
            if "I_influencer" not in frame.columns:
                raise DataUnavailableError("hourly features are missing I_influencer")
            points = pd.DataFrame(
                {
                    "coin": frame["coin"],
                    "timestamp_utc": frame["timestamp_utc"],
                    "stream": "influencer",
                    "I_influencer": frame["I_influencer"],
                }
            )
        else:
            columns = {
                "S": f"S_{stream}",
                "dS": f"dS_{stream}",
                "D": f"D_{stream}",
                "A": f"A_{stream}",
                "S_plain": f"S_plain_{stream}",
                "missing": f"missing_{stream}",
            }
            absent = [column for column in columns.values() if column not in frame.columns]
            if absent:
                raise DataUnavailableError(f"hourly features are missing columns: {absent}")
            points = pd.DataFrame(
                {
                    "coin": frame["coin"],
                    "timestamp_utc": frame["timestamp_utc"],
                    "stream": stream,
                    **{name: frame[source] for name, source in columns.items()},
                }
            )
        points = points.reset_index(drop=True)
        total = len(points)
        page = points.iloc[offset : offset + limit]
        return {
            **self._meta(last_updated=_file_mtime(path)),
            "coin": coin,
            "stream": stream,
            "start": start,
            "end": end,
            "items": _sanitize_records(page),
            "total": total,
            "limit": limit,
            "offset": offset,
            "source": HOURLY_FEATURES_FILENAME,
            "synthetic_demo": self.demo_processed,
        }

    # --------------------------------------------------------------- features
    def features(self, coin: str, *, limit: int, offset: int) -> dict[str, Any]:
        coin = self._validate_coin(coin)
        hourly_path = self.processed_dir / HOURLY_FEATURES_FILENAME
        market_path = self.processed_dir / MARKET_FEATURES_FILENAME
        if hourly_path.exists():
            hourly = pd.read_parquet(hourly_path)
            selected = hourly[hourly["coin"].astype(str) == coin]
            selected = self._filter_times(selected, None, None)
            if not selected.empty:
                total = len(selected)
                page = selected.iloc[offset : offset + limit]
                return {
                    **self._meta(last_updated=_file_mtime(hourly_path)),
                    "coin": coin,
                    "source": HOURLY_FEATURES_FILENAME,
                    "complete": True,
                    "items": _sanitize_records(page),
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                    "synthetic_demo": self.demo_processed,
                }
        if market_path.exists():
            market = pd.read_parquet(market_path)
            selected = market[market["coin"].astype(str) == coin]
            selected = self._filter_times(selected, None, None)
            if not selected.empty:
                total = len(selected)
                page = selected.iloc[offset : offset + limit]
                return {
                    **self._meta(last_updated=_file_mtime(market_path)),
                    "coin": coin,
                    "source": MARKET_FEATURES_FILENAME,
                    "complete": False,
                    "items": _sanitize_records(page),
                    "total": total,
                    "limit": limit,
                    "offset": offset,
                    "synthetic_demo": self.demo_processed,
                }
        raise DataUnavailableError(
            f"no feature table rows for {coin}; run the features stage after ingestion"
        )

    # ------------------------------------------------------------ experiments
    def _run_dir(self, run_id: str) -> Path:
        if not RUN_ID_PATTERN.fullmatch(run_id) or ".." in run_id:
            raise RunNotFoundError(f"invalid run id: {run_id!r}")
        root = self.results_dir.resolve()
        candidate = (self.results_dir / run_id).resolve()
        if candidate.parent != root or not candidate.is_dir():
            raise RunNotFoundError(f"experiment run not found: {run_id}")
        return candidate

    def _load_metadata(self, run_dir: Path) -> dict[str, Any]:
        metadata_path = run_dir / METADATA_FILENAME
        if not metadata_path.exists():
            raise RunNotFoundError(f"run metadata not found for {run_dir.name}")
        try:
            return json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DataUnavailableError(f"run metadata is unreadable for {run_dir.name}") from exc

    def _metadata_summary(self, run_dir: Path, metadata: dict[str, Any]) -> dict[str, Any]:
        metadata_path = run_dir / METADATA_FILENAME
        created = metadata.get("created_at_utc")
        created_dt = _parse_utc_value(created) if created else _file_mtime(metadata_path)
        snapshot = metadata.get("config_snapshot") or {}
        raw_dir = str((snapshot.get("data") or {}).get("raw_dir", ""))
        synthetic = "demo" in raw_dir.lower() or "demo" in str(self.results_dir).lower()
        git_dirty = metadata.get("git_dirty")
        return {
            "run_id": str(metadata.get("run_id", run_dir.name)),
            "created_at_utc": created_dt,
            "git_hash": str(metadata.get("git_hash", "unknown")),
            "git_dirty": bool(git_dirty) if git_dirty is not None else None,
            "seed": int(metadata.get("seed", 0)),
            "coins": [str(item) for item in metadata.get("coins", [])],
            "models": [str(item) for item in metadata.get("models", [])],
            "settings": [str(item) for item in metadata.get("settings", [])],
            "n_results": len(metadata.get("results", []) or []),
            "n_skipped": len(metadata.get("skipped", []) or []),
            "has_report": (run_dir / "report.md").exists(),
            "has_backtest": (run_dir / BACKTEST_FILENAME).exists(),
            "has_ablation": (run_dir / "ablation_metrics.parquet").exists(),
            "synthetic_demo": synthetic,
        }

    def _all_run_summaries(self) -> list[dict[str, Any]]:
        if not self.results_dir.exists():
            return []
        summaries: list[dict[str, Any]] = []
        for child in sorted(self.results_dir.iterdir()):
            if (
                not child.is_dir()
                or child.is_symlink()
                or not RUN_ID_PATTERN.fullmatch(child.name)
            ):
                continue
            metadata_path = child / METADATA_FILENAME
            if not metadata_path.exists():
                continue
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                summaries.append(self._metadata_summary(child, metadata))
            except (OSError, json.JSONDecodeError, ApiServiceError):
                continue
        summaries.sort(
            key=lambda item: (item["created_at_utc"], item["run_id"]),
            reverse=True,
        )
        return summaries

    def experiments(self, *, limit: int, offset: int) -> dict[str, Any]:
        summaries = self._all_run_summaries()
        last_updated = max((item["created_at_utc"] for item in summaries), default=None)
        total = len(summaries)
        page = summaries[offset : offset + limit]
        synthetic = self.demo_results or any(item["synthetic_demo"] for item in summaries)
        return {
            **self._meta(last_updated=last_updated),
            "items": page,
            "total": total,
            "limit": limit,
            "offset": offset,
            "synthetic_demo": synthetic,
        }

    def experiment_results(self, run_id: str, *, limit: int, offset: int) -> dict[str, Any]:
        run_dir = self._run_dir(run_id)
        metadata = self._load_metadata(run_dir)
        source_path: Path | None = None
        name = ""
        for candidate in RESULT_FILE_PREFERENCE:
            path = run_dir / candidate
            if path.exists():
                source_path = path
                name = candidate
                break
        if source_path is None:
            raise DataUnavailableError(
                f"no saved metric results for run {run_id}; run eval or report first"
            )
        frame = pd.read_parquet(source_path)
        total = len(frame)
        page = frame.iloc[offset : offset + limit]
        compact_metadata = self._metadata_summary(run_dir, metadata)
        compact_metadata = {
            key: _sanitize(value) for key, value in compact_metadata.items()
        }
        return {
            **self._meta(
                model_version=self._run_model_version(metadata),
                last_updated=_file_mtime(source_path),
            ),
            "run_id": run_dir.name,
            "metadata": compact_metadata,
            "results_source": name,
            "items": _sanitize_records(page),
            "total": total,
            "limit": limit,
            "offset": offset,
            "synthetic_demo": bool(compact_metadata.get("synthetic_demo")),
        }

    def backtest(self, run_id: str, *, limit: int, offset: int) -> dict[str, Any]:
        run_dir = self._run_dir(run_id)
        metadata = self._load_metadata(run_dir)
        path = run_dir / BACKTEST_FILENAME
        if not path.exists():
            raise DataUnavailableError(
                f"backtest output not available for run {run_id}; run train with a Phase 5 model"
            )
        frame = pd.read_parquet(path)
        total = len(frame)
        page = frame.iloc[offset : offset + limit]
        return {
            **self._meta(
                model_version=self._run_model_version(metadata),
                last_updated=_file_mtime(path),
            ),
            "run_id": run_dir.name,
            "items": _sanitize_records(page),
            "total": total,
            "limit": limit,
            "offset": offset,
            "source": BACKTEST_FILENAME,
            "synthetic_demo": bool(
                self._metadata_summary(run_dir, metadata).get("synthetic_demo")
            ),
        }

    # ---------------------------------------------------------------- predict
    def _find_artifact(
        self,
        *,
        coin: str,
        model: str,
        setting: str,
        run_id: str | None,
    ) -> tuple[Path, dict[str, Any], Path, dict[str, Any]]:
        candidates: list[tuple[datetime, int, int, Path, dict[str, Any], Path, dict[str, Any]]] = []
        if run_id is not None:
            run_dirs = [self._run_dir(run_id)]
        elif not self.results_dir.exists():
            run_dirs = []
        else:
            run_dirs = [
                child
                for child in sorted(self.results_dir.iterdir())
                if child.is_dir()
                and not child.is_symlink()
                and RUN_ID_PATTERN.fullmatch(child.name)
                and (child / METADATA_FILENAME).exists()
                and (child / "models").is_dir()
            ]
        for run_dir in run_dirs:
            metadata = self._load_metadata(run_dir)
            run_created_raw = metadata.get("created_at_utc")
            run_created = (
                _parse_utc_value(run_created_raw)
                if run_created_raw
                else _file_mtime(run_dir / METADATA_FILENAME)
            )
            models_dir = run_dir / "models"
            if not models_dir.is_dir():
                continue
            for manifest_path in models_dir.glob("*/manifest.json"):
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if (
                    manifest.get("artifact_format") != "cryptoverse-xgboost-v1"
                    or manifest.get("coin") != coin
                    or manifest.get("model") != model
                    or manifest.get("setting") != setting
                ):
                    continue
                candidates.append(
                    (
                        run_created,
                        int(manifest.get("fold", -1)),
                        int(manifest.get("seed", 0)),
                        manifest_path.parent,
                        manifest,
                        run_dir,
                        metadata,
                    )
                )
        if not candidates:
            target = f"run {run_id}" if run_id else "any saved run"
            raise PredictionUnavailableError(
                f"no saved XGBoost model artifact for {model}/{setting}/{coin} in {target}; "
                "run train to export model artifacts"
            )
        candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        _, _, _, artifact_dir, manifest, run_dir, metadata = candidates[0]
        return artifact_dir, manifest, run_dir, metadata

    def _read_feature_row(
        self,
        coin: str,
        setting: str,
        hour: datetime,
    ) -> tuple[dict[str, Any], Path, str]:
        hourly_path = self.processed_dir / HOURLY_FEATURES_FILENAME
        market_path = self.processed_dir / MARKET_FEATURES_FILENAME
        candidates: list[tuple[Path, str]]
        if setting == "A":
            candidates = [(market_path, MARKET_FEATURES_FILENAME), (hourly_path, HOURLY_FEATURES_FILENAME)]
        else:
            candidates = [(hourly_path, HOURLY_FEATURES_FILENAME)]
        for path, name in candidates:
            if not path.exists():
                continue
            frame = pd.read_parquet(path)
            if "coin" not in frame.columns or "timestamp_utc" not in frame.columns:
                continue
            frame = frame[frame["coin"].astype(str) == coin]
            frame = self._filter_times(frame, None, hour)
            if frame.empty:
                continue
            row = frame.iloc[-1].to_dict()
            row["timestamp_utc"] = _parse_utc_value(frame.iloc[-1]["timestamp_utc"])
            row["coin"] = str(row["coin"])
            return row, path, name
        raise DataUnavailableError(
            f"no stored features for {coin} at or before {format_utc(hour)}; "
            "run the features stage first"
        )

    def predict(
        self,
        coin: str,
        hour: datetime,
        *,
        model: str | None = None,
        setting: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        coin = self._validate_coin(coin)
        chosen_model = model or self.config.api.default_model
        chosen_setting = setting or (
            "C" if chosen_model == "credsent_xgb" else self.config.api.default_setting
        )
        if chosen_model not in {"xgboost", "credsent_xgb"}:
            raise InvalidRequestError("saved-model prediction supports xgboost and credsent_xgb")
        if chosen_setting not in {"A", "B", "C"}:
            raise InvalidRequestError("setting must be A, B or C")
        if chosen_model == "credsent_xgb" and chosen_setting != "C":
            raise InvalidRequestError("credsent_xgb is defined only for setting C")
        if hour.tzinfo is None or hour.utcoffset() is None:
            raise InvalidRequestError("hour must be timezone-aware")
        hour = hour.astimezone(UTC)

        artifact_dir, manifest, run_dir, run_metadata = self._find_artifact(
            coin=coin,
            model=chosen_model,
            setting=chosen_setting,
            run_id=run_id,
        )
        feature_names = [str(name) for name in manifest.get("feature_names", [])]
        if not feature_names:
            raise PredictionUnavailableError("saved model manifest has no feature_names")
        feature_row, feature_path, feature_source = self._read_feature_row(coin, chosen_setting, hour)
        feature_frame = pd.DataFrame([feature_row])
        include_influencer = "I_influencer" in feature_names
        try:
            encoded = encode_setting_features(
                feature_frame,
                chosen_setting,
                return_lags=self.config.features.return_lags_hours,
                include_influencer=include_influencer,
            )
        except ValueError as exc:
            raise DataUnavailableError(
                f"saved model requires setting {chosen_setting} features unavailable in {feature_source}: {exc}"
            ) from exc
        missing = [name for name in feature_names if name not in encoded.columns]
        if missing:
            raise DataUnavailableError(
                f"saved model requires features missing from {feature_source}: {missing}"
            )
        matrix = encoded[feature_names].to_numpy(dtype=float)
        if not np.isfinite(matrix).all():
            raise DataUnavailableError("latest feature row contains null or non-finite model values")

        try:
            import xgboost as xgb
        except ImportError as exc:  # pragma: no cover - only without ml extra
            raise PredictionUnavailableError(
                "xgboost is not installed; install the ml extra to serve predictions"
            ) from exc

        regressor_path = artifact_dir / str(manifest.get("regressor_file", "regressor.json"))
        if not regressor_path.exists():
            raise PredictionUnavailableError("saved regressor artifact file is missing")
        regressor = xgb.Booster()
        regressor.load_model(str(regressor_path))
        dmatrix = xgb.DMatrix(matrix, feature_names=feature_names)
        y_hat = float(np.asarray(regressor.predict(dmatrix), dtype=float)[0])
        if not math.isfinite(y_hat):
            raise PredictionUnavailableError("saved model produced a non-finite return prediction")

        classifier_file = manifest.get("classifier_file")
        if classifier_file:
            classifier_path = artifact_dir / str(classifier_file)
            if not classifier_path.exists():
                raise PredictionUnavailableError("saved classifier artifact file is missing")
            classifier = xgb.Booster()
            classifier.load_model(str(classifier_path))
            p_up = float(np.asarray(classifier.predict(dmatrix), dtype=float)[0])
        elif manifest.get("base_rate") is not None:
            p_up = float(manifest["base_rate"])
        else:
            raise PredictionUnavailableError("saved model artifact has no classifier or base rate")
        p_up = float(min(1.0, max(0.0, p_up)))
        threshold = float(manifest.get("threshold", 0.5))
        position = 1 if p_up > threshold else 0
        times = [_file_mtime(regressor_path)]
        if manifest.get("classifier_file"):
            times.append(_file_mtime(artifact_dir / str(manifest["classifier_file"])))
        times.append(_file_mtime(artifact_dir / "manifest.json"))
        return {
            **self._meta(
                model_version=(
                    f"{run_dir.name}:{chosen_model}:{chosen_setting}:"
                    f"seed{int(manifest.get('seed', 0))}:fold{int(manifest.get('fold', -1))}"
                ),
                last_updated=max(times),
            ),
            "run_id": run_dir.name,
            "coin": coin,
            "model": chosen_model,
            "setting": chosen_setting,
            "requested_hour_utc": hour,
            "feature_timestamp_utc": feature_row["timestamp_utc"],
            "feature_source": feature_source,
            "y_hat_return": y_hat,
            "p_up": p_up,
            "threshold": threshold,
            "position": position,
            "seed": int(manifest.get("seed", 0)),
            "fold": int(manifest.get("fold", -1)),
            "trained_until_utc": manifest.get("trained_until_utc"),
            "synthetic_demo": self.demo_processed
            or bool(self._metadata_summary(run_dir, run_metadata).get("synthetic_demo")),
        }
