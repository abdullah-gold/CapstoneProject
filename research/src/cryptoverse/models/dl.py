"""PyTorch LSTM, GRU and small Transformer forecasters with multi-task loss."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

from ..config import DLConfig
from ..utils.seeds import set_seed
from .base import Forecast

NEURAL_MODELS = ("lstm", "gru", "transformer")


def _as_sequence_array(X: np.ndarray | pd.DataFrame, name: str) -> np.ndarray:
    values = np.asarray(X, dtype=float)
    if values.ndim != 3:
        raise ValueError(f"{name} must be a 3D array (samples, sequence_length, features)")
    if values.shape[0] == 0 or values.shape[1] == 0 or values.shape[2] == 0:
        raise ValueError(f"{name} must not have an empty dimension")
    if not np.isfinite(values).all():
        raise ValueError(f"{name} contains null or non-finite values")
    return values


def _as_vector(y: np.ndarray | pd.Series | pd.DataFrame, name: str) -> np.ndarray:
    values = np.asarray(y, dtype=float)
    if values.ndim != 1:
        raise ValueError(f"{name} must be 1D")
    if not np.isfinite(values).all():
        raise ValueError(f"{name} contains null or non-finite values")
    return values


def build_sequence_windows(
    context_features: np.ndarray | pd.DataFrame,
    context_timestamps: pd.DatetimeIndex | pd.Series,
    target_timestamps: pd.DatetimeIndex | pd.Series,
    sequence_length: int,
    *,
    freq: str = "1h",
) -> tuple[np.ndarray, np.ndarray]:
    """Build trailing windows from context features ending at each target bar.

    ``context_features`` may contain rows beyond the target window; only rows
    up to and including each target timestamp enter its window. Returns
    ``(windows, valid_mask)`` where ``windows`` has shape
    ``(len(target_timestamps), sequence_length, n_features)``. A target row is
    invalid if it lacks enough contiguous preceding hourly context.
    """
    if int(sequence_length) < 1:
        raise ValueError("sequence_length must be positive")
    features = np.asarray(context_features, dtype=float)
    if features.ndim != 2:
        raise ValueError("context_features must be 2D")
    if not np.isfinite(features).all():
        raise ValueError("context_features contains null or non-finite values")
    context_idx = pd.DatetimeIndex(pd.to_datetime(context_timestamps, utc=True))
    target_idx = pd.DatetimeIndex(pd.to_datetime(target_timestamps, utc=True))
    if len(context_idx) != len(features):
        raise ValueError("context_features and context_timestamps lengths differ")
    if len(context_idx) == 0:
        raise ValueError("context_timestamps must not be empty")
    if not context_idx.is_monotonic_increasing or context_idx.has_duplicates:
        raise ValueError("context_timestamps must be strictly increasing")
    position = {timestamp: index for index, timestamp in enumerate(context_idx)}
    missing = [timestamp for timestamp in target_idx if timestamp not in position]
    if missing:
        raise ValueError(f"target timestamps are missing from context: {missing[0]}")
    step = pd.Timedelta(freq)
    length = int(sequence_length)
    windows = np.zeros((len(target_idx), length, features.shape[1]), dtype=float)
    valid = np.zeros(len(target_idx), dtype=bool)
    for row, timestamp in enumerate(target_idx):
        end = position[timestamp]
        start = end - length + 1
        if start < 0:
            continue
        window_times = context_idx[start : end + 1]
        if len(window_times) != length:
            continue
        if not np.all(np.diff(window_times.asi8) == step.value):
            continue
        windows[row] = features[start : end + 1]
        valid[row] = True
    return windows, valid


def fit_sequence_scaler(X_fit: np.ndarray) -> StandardScaler:
    """Fit a feature StandardScaler on training sequences only.

    The scaler is fit over all time steps of the fit-slice sequences. Validation
    and test sequences are only transformed with these training statistics.
    """
    array = _as_sequence_array(X_fit, "X_fit")
    scaler = StandardScaler()
    scaler.fit(array.reshape(-1, array.shape[-1]))
    return scaler


def _build_torch_model(model_name: str, input_size: int, seq_len: int, cfg: DLConfig) -> Any:
    import torch
    from torch import nn

    class RecurrentForecaster(nn.Module):
        def __init__(self, kind: str) -> None:
            super().__init__()
            cell = nn.LSTM if kind == "lstm" else nn.GRU
            layer_dropout = float(cfg.dropout) if int(cfg.num_layers) > 1 else 0.0
            self.rnn = cell(
                input_size=input_size,
                hidden_size=int(cfg.hidden_size),
                num_layers=int(cfg.num_layers),
                dropout=layer_dropout,
                batch_first=True,
            )
            self.dropout = nn.Dropout(float(cfg.dropout))
            self.return_head = nn.Linear(int(cfg.hidden_size), 1)
            self.direction_head = nn.Linear(int(cfg.hidden_size), 1)

        def forward(self, x: Any) -> tuple[Any, Any]:
            output, _ = self.rnn(x)
            hidden = self.dropout(output[:, -1, :])
            return self.return_head(hidden).squeeze(-1), self.direction_head(hidden).squeeze(-1)

    class TransformerForecaster(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            d_model = int(cfg.d_model)
            nhead = int(cfg.transformer_heads)
            if d_model % nhead != 0:
                raise ValueError("d_model must be divisible by transformer_heads")
            self.input_projection = nn.Linear(input_size, d_model)
            position = torch.arange(seq_len, dtype=torch.float32).unsqueeze(1)
            div = torch.exp(torch.arange(0, d_model, 2, dtype=torch.float32) * (-np.log(10000.0) / d_model))
            encoding = torch.zeros(seq_len, d_model)
            encoding[:, 0::2] = torch.sin(position * div)
            if d_model % 2 == 1:
                encoding[:, 1::2] = torch.cos(position * div[:-1])
            else:
                encoding[:, 1::2] = torch.cos(position * div)
            self.register_buffer("positional", encoding.unsqueeze(0), persistent=False)
            layer = nn.TransformerEncoderLayer(
                d_model=d_model,
                nhead=nhead,
                dim_feedforward=2 * d_model,
                dropout=float(cfg.dropout),
                activation="gelu",
                batch_first=True,
            )
            self.encoder = nn.TransformerEncoder(layer, num_layers=int(cfg.transformer_layers))
            self.dropout = nn.Dropout(float(cfg.dropout))
            self.return_head = nn.Linear(d_model, 1)
            self.direction_head = nn.Linear(d_model, 1)

        def forward(self, x: Any) -> tuple[Any, Any]:
            hidden = self.input_projection(x) + self.positional[:, : x.shape[1], :]
            encoded = self.encoder(hidden)
            pooled = self.dropout(encoded.mean(dim=1))
            return self.return_head(pooled).squeeze(-1), self.direction_head(pooled).squeeze(-1)

    if model_name in {"lstm", "gru"}:
        return RecurrentForecaster(model_name)
    if model_name == "transformer":
        return TransformerForecaster()
    raise ValueError(f"unsupported neural model: {model_name}")


def fit_predict_neural(
    model_name: str,
    X_fit: np.ndarray | pd.DataFrame,
    y_return_fit: np.ndarray | pd.Series,
    y_direction_fit: np.ndarray | pd.Series,
    X_val: np.ndarray | pd.DataFrame,
    y_return_val: np.ndarray | pd.Series,
    y_direction_val: np.ndarray | pd.Series,
    X_test: np.ndarray | pd.DataFrame,
    cfg: DLConfig,
    seed: int,
    *,
    X_calibration: np.ndarray | pd.DataFrame | None = None,
) -> Forecast:
    """Train a neural model with Huber+BCE, early stopping and return predictions.

    Input scaling and return-target scaling are fit only on the fit slice;
    validation is used only for early stopping, and test/calibration features
    never enter fitting or scaling.
    """
    if model_name not in NEURAL_MODELS:
        raise ValueError(f"unsupported neural model: {model_name}")
    try:
        import torch
        from torch import nn
    except ImportError as exc:  # pragma: no cover - exercised only without extra
        raise RuntimeError(
            "torch is not installed; run `uv sync --extra dev --extra ml --extra dl`"
        ) from exc

    X_fit_raw = _as_sequence_array(X_fit, "X_fit")
    X_val_raw = _as_sequence_array(X_val, "X_val")
    X_test_raw = _as_sequence_array(X_test, "X_test")
    X_cal_raw = (
        _as_sequence_array(X_calibration, "X_calibration")
        if X_calibration is not None
        else None
    )
    if (
        X_fit_raw.shape[1:] != X_val_raw.shape[1:]
        or X_fit_raw.shape[1:] != X_test_raw.shape[1:]
        or (X_cal_raw is not None and X_fit_raw.shape[1:] != X_cal_raw.shape[1:])
    ):
        raise ValueError(
            "X_fit, X_val, X_test and X_calibration must share sequence length and feature count"
        )
    ret_fit = _as_vector(y_return_fit, "y_return_fit")
    ret_val = _as_vector(y_return_val, "y_return_val")
    dir_fit = _as_vector(y_direction_fit, "y_direction_fit")
    dir_val = _as_vector(y_direction_val, "y_direction_val")
    if len(ret_fit) != len(X_fit_raw) or len(dir_fit) != len(X_fit_raw):
        raise ValueError("fit X and target lengths differ")
    if len(ret_val) != len(X_val_raw) or len(dir_val) != len(X_val_raw):
        raise ValueError("validation X and target lengths differ")
    if not set(np.unique(dir_fit)).issubset({0.0, 1.0}) or not set(np.unique(dir_val)).issubset(
        {0.0, 1.0}
    ):
        raise ValueError("direction labels must be 0 or 1")

    _n_fit, seq_len, n_features = X_fit_raw.shape
    feature_scaler = fit_sequence_scaler(X_fit_raw)
    X_fit_scaled = feature_scaler.transform(X_fit_raw.reshape(-1, n_features)).reshape(X_fit_raw.shape)
    X_val_scaled = feature_scaler.transform(X_val_raw.reshape(-1, n_features)).reshape(X_val_raw.shape)
    X_test_scaled = feature_scaler.transform(X_test_raw.reshape(-1, n_features)).reshape(
        X_test_raw.shape
    )
    X_cal_scaled = (
        feature_scaler.transform(X_cal_raw.reshape(-1, n_features)).reshape(X_cal_raw.shape)
        if X_cal_raw is not None
        else None
    )
    target_mean = float(np.mean(ret_fit))
    target_std = float(np.std(ret_fit))
    if not np.isfinite(target_std) or target_std < 1e-12:
        target_std = 1.0
    ret_fit_scaled = (ret_fit - target_mean) / target_std
    ret_val_scaled = (ret_val - target_mean) / target_std

    # Small CPU models train faster and more reproducibly on one thread, and
    # this avoids thread oversubscription when several processes/tests run.
    torch.set_num_threads(1)
    set_seed(int(seed))
    model = _build_torch_model(model_name, n_features, seq_len, cfg)
    optimizer = torch.optim.Adam(model.parameters(), lr=float(cfg.learning_rate))
    huber = nn.HuberLoss(delta=float(cfg.huber_delta))
    bce = nn.BCEWithLogitsLoss()

    fit_x = torch.tensor(X_fit_scaled, dtype=torch.float32)
    fit_ret = torch.tensor(ret_fit_scaled, dtype=torch.float32)
    fit_dir = torch.tensor(dir_fit, dtype=torch.float32)
    val_x = torch.tensor(X_val_scaled, dtype=torch.float32)
    val_ret = torch.tensor(ret_val_scaled, dtype=torch.float32)
    val_dir = torch.tensor(dir_val, dtype=torch.float32)

    batch_size = int(cfg.batch_size)
    generator = torch.Generator()
    generator.manual_seed(int(seed))
    best_state: dict[str, Any] | None = None
    best_loss = float("inf")
    best_epoch = 0
    epochs_run = 0
    stale_epochs = 0
    n_fit = len(ret_fit)
    for epoch in range(1, int(cfg.max_epochs) + 1):
        model.train()
        permutation = torch.randperm(n_fit, generator=generator)
        for start in range(0, n_fit, batch_size):
            indices = permutation[start : start + batch_size]
            optimizer.zero_grad()
            predicted_return, logits = model(fit_x[indices])
            loss = huber(predicted_return, fit_ret[indices]) + bce(logits, fit_dir[indices])
            loss.backward()
            optimizer.step()
        epochs_run = epoch
        model.eval()
        with torch.no_grad():
            val_predicted_return, val_logits = model(val_x)
            val_loss = float(
                (huber(val_predicted_return, val_ret) + bce(val_logits, val_dir)).item()
            )
        if not np.isfinite(val_loss):
            raise RuntimeError(f"{model_name} produced a non-finite validation loss")
        if val_loss < best_loss - 1e-9:
            best_loss = val_loss
            best_epoch = epoch
            best_state = {key: value.detach().clone() for key, value in model.state_dict().items()}
            stale_epochs = 0
        else:
            stale_epochs += 1
            if stale_epochs >= int(cfg.patience):
                break
    if best_state is None:
        raise RuntimeError(f"{model_name} training did not produce a model state")
    model.load_state_dict(best_state)
    model.eval()

    def _predict(array: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        tensor = torch.tensor(array, dtype=torch.float32)
        with torch.no_grad():
            predicted_scaled, logits = model(tensor)
            returns = predicted_scaled.detach().cpu().numpy().astype(float) * target_std + target_mean
            probabilities = torch.sigmoid(logits).detach().cpu().numpy().astype(float)
        return returns, probabilities

    y_hat, p_up = _predict(X_test_scaled)
    _, validation_p_up = _predict(X_val_scaled)
    calibration_y_hat = (
        _predict(X_cal_scaled)[0] if X_cal_scaled is not None else None
    )
    p_up = np.clip(p_up, 0.0, 1.0)
    validation_p_up = np.clip(validation_p_up, 0.0, 1.0)
    if (
        not np.isfinite(y_hat).all()
        or not np.isfinite(p_up).all()
        or (calibration_y_hat is not None and not np.isfinite(calibration_y_hat).all())
    ):
        raise RuntimeError(f"{model_name} produced non-finite predictions")
    details: dict[str, Any] = {
        "epochs_run": int(epochs_run),
        "best_epoch": int(best_epoch),
        "best_val_loss": float(best_loss),
        "n_fit": int(n_fit),
        "n_val": int(len(ret_val)),
        "n_test": int(len(X_test_raw)),
        "sequence_length": int(seq_len),
        "n_features": int(n_features),
        "target_mean": float(target_mean),
        "target_std": float(target_std),
        "hidden_size": int(cfg.hidden_size),
        "num_layers": int(cfg.num_layers),
        "d_model": int(cfg.d_model),
        "transformer_layers": int(cfg.transformer_layers),
        "transformer_heads": int(cfg.transformer_heads),
        "loss": "huber_return_standardized_plus_bce_direction",
    }
    if calibration_y_hat is not None:
        details["n_calibration"] = int(len(calibration_y_hat))
    return Forecast(
        y_hat_return=y_hat,
        p_up=p_up,
        details=details,
        validation_p_up=validation_p_up,
        calibration_y_hat_return=calibration_y_hat,
    )
