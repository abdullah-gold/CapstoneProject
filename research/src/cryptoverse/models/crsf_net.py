"""CRSF-Net: two-branch GRU with a sigmoid regime gate (optional setting-C model).

The market branch consumes market features and the sentiment branch consumes
setting-C sentiment/stream features. Regime is supplied separately as a
categorical input to the gate over ``[h_market; h_sentiment; regime]``. The
gated blend feeds shared return and direction heads trained with the same
Huber + BCE multi-task objective as the other neural forecasters.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

from ..config import DLConfig
from ..utils.seeds import set_seed
from .base import Forecast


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


def _as_regime(values: np.ndarray | pd.Series | list[int], name: str) -> np.ndarray:
    array = np.asarray(values, dtype=float)
    if array.ndim != 1:
        raise ValueError(f"{name} must be 1D")
    if not np.isfinite(array).all():
        raise ValueError(f"{name} contains null or non-finite values")
    if not set(np.unique(array)).issubset({0.0, 1.0, 2.0}):
        raise ValueError(f"{name} codes must be 0, 1 or 2")
    return array.astype(int)


def _fit_branch_scaler(X: np.ndarray) -> StandardScaler:
    scaler = StandardScaler()
    scaler.fit(X.reshape(-1, X.shape[-1]))
    return scaler


def _build_crsf_net(market_features: int, sentiment_features: int, cfg: DLConfig) -> Any:
    import torch
    from torch import nn

    class CRSFNet(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            hidden = int(cfg.hidden_size)
            num_layers = int(cfg.num_layers)
            layer_dropout = float(cfg.dropout) if num_layers > 1 else 0.0
            self.market_gru = nn.GRU(
                input_size=market_features,
                hidden_size=hidden,
                num_layers=num_layers,
                dropout=layer_dropout,
                batch_first=True,
            )
            self.sentiment_gru = nn.GRU(
                input_size=sentiment_features,
                hidden_size=hidden,
                num_layers=num_layers,
                dropout=layer_dropout,
                batch_first=True,
            )
            # Gate input is [h_market; h_sentiment; one_hot(regime)].
            self.gate = nn.Linear(2 * hidden + 3, 1)
            self.dropout = nn.Dropout(float(cfg.dropout))
            self.return_head = nn.Linear(hidden, 1)
            self.direction_head = nn.Linear(hidden, 1)

        def forward(
            self,
            market_x: Any,
            sentiment_x: Any,
            regime: Any,
        ) -> tuple[Any, Any, Any]:
            market_output, _ = self.market_gru(market_x)
            sentiment_output, _ = self.sentiment_gru(sentiment_x)
            h_market = self.dropout(market_output[:, -1, :])
            h_sentiment = self.dropout(sentiment_output[:, -1, :])
            regime_one_hot = torch.nn.functional.one_hot(regime.long(), num_classes=3).to(
                dtype=h_market.dtype
            )
            gate = torch.sigmoid(
                self.gate(torch.cat([h_market, h_sentiment, regime_one_hot], dim=-1))
            )
            fused = gate * h_market + (1.0 - gate) * h_sentiment
            return (
                self.return_head(fused).squeeze(-1),
                self.direction_head(fused).squeeze(-1),
                gate.squeeze(-1),
            )

    return CRSFNet()


def fit_predict_crsf_net(
    X_market_fit: np.ndarray | pd.DataFrame,
    X_sentiment_fit: np.ndarray | pd.DataFrame,
    regime_fit: np.ndarray | pd.Series,
    y_return_fit: np.ndarray | pd.Series,
    y_direction_fit: np.ndarray | pd.Series,
    X_market_val: np.ndarray | pd.DataFrame,
    X_sentiment_val: np.ndarray | pd.DataFrame,
    regime_val: np.ndarray | pd.Series,
    y_return_val: np.ndarray | pd.Series,
    y_direction_val: np.ndarray | pd.Series,
    X_market_test: np.ndarray | pd.DataFrame,
    X_sentiment_test: np.ndarray | pd.DataFrame,
    regime_test: np.ndarray | pd.Series,
    cfg: DLConfig,
    seed: int,
    *,
    X_market_calibration: np.ndarray | pd.DataFrame | None = None,
    X_sentiment_calibration: np.ndarray | pd.DataFrame | None = None,
    regime_calibration: np.ndarray | pd.Series | None = None,
) -> Forecast:
    """Train CRSF-Net on fit/validation slices and predict test/calibration rows.

    Branch scalers and return-target scaling are fit only on the fit slice;
    validation is used only for early stopping, and test/calibration arrays
    never enter fitting or scaling.
    """
    try:
        import torch
        from torch import nn
    except ImportError as exc:  # pragma: no cover - exercised only without extra
        raise RuntimeError(
            "torch is not installed; run `uv sync --extra dev --extra ml --extra dl`"
        ) from exc

    market_fit = _as_sequence_array(X_market_fit, "X_market_fit")
    sentiment_fit = _as_sequence_array(X_sentiment_fit, "X_sentiment_fit")
    market_val = _as_sequence_array(X_market_val, "X_market_val")
    sentiment_val = _as_sequence_array(X_sentiment_val, "X_sentiment_val")
    market_test = _as_sequence_array(X_market_test, "X_market_test")
    sentiment_test = _as_sequence_array(X_sentiment_test, "X_sentiment_test")
    reg_fit = _as_regime(regime_fit, "regime_fit")
    reg_val = _as_regime(regime_val, "regime_val")
    reg_test = _as_regime(regime_test, "regime_test")

    calibration_values = (X_market_calibration, X_sentiment_calibration, regime_calibration)
    if any(value is None for value in calibration_values) and not all(
        value is None for value in calibration_values
    ):
        raise ValueError(
            "X_market_calibration, X_sentiment_calibration and regime_calibration must be provided together"
        )
    market_cal = (
        _as_sequence_array(X_market_calibration, "X_market_calibration")
        if X_market_calibration is not None
        else None
    )
    sentiment_cal = (
        _as_sequence_array(X_sentiment_calibration, "X_sentiment_calibration")
        if X_sentiment_calibration is not None
        else None
    )
    reg_cal = (
        _as_regime(regime_calibration, "regime_calibration")
        if regime_calibration is not None
        else None
    )

    for split_name, market, sentiment, regime in (
        ("fit", market_fit, sentiment_fit, reg_fit),
        ("validation", market_val, sentiment_val, reg_val),
        ("test", market_test, sentiment_test, reg_test),
    ):
        if len(market) != len(sentiment) or len(market) != len(regime):
            raise ValueError(f"{split_name} market, sentiment and regime lengths differ")
        if market.shape[:2] != sentiment.shape[:2] or market.shape[:2] != (
            len(regime),
            market.shape[1],
        ):
            raise ValueError(
                f"{split_name} market and sentiment sequences must share sample count and length"
            )
    if market_val.shape[1:] != market_fit.shape[1:] or market_test.shape[1:] != market_fit.shape[1:]:
        raise ValueError("all splits must share sequence length")
    if (
        sentiment_val.shape[1] != sentiment_fit.shape[1]
        or sentiment_test.shape[1] != sentiment_fit.shape[1]
        or sentiment_val.shape[2] != sentiment_fit.shape[2]
        or sentiment_test.shape[2] != sentiment_fit.shape[2]
    ):
        raise ValueError("all splits must share sentiment sequence shape")
    if market_val.shape[2] != market_fit.shape[2] or market_test.shape[2] != market_fit.shape[2]:
        raise ValueError("all splits must share market feature count")
    if market_cal is not None:
        assert sentiment_cal is not None and reg_cal is not None
        if len(market_cal) != len(sentiment_cal) or len(market_cal) != len(reg_cal):
            raise ValueError("calibration market, sentiment and regime lengths differ")
        if market_cal.shape[1:] != market_fit.shape[1:] or sentiment_cal.shape[1:] != sentiment_fit.shape[1:]:
            raise ValueError("calibration sequences must match fit sequence and feature shapes")

    ret_fit = _as_vector(y_return_fit, "y_return_fit")
    ret_val = _as_vector(y_return_val, "y_return_val")
    dir_fit = _as_vector(y_direction_fit, "y_direction_fit")
    dir_val = _as_vector(y_direction_val, "y_direction_val")
    if len(ret_fit) != len(market_fit) or len(dir_fit) != len(market_fit):
        raise ValueError("fit sequence and target lengths differ")
    if len(ret_val) != len(market_val) or len(dir_val) != len(market_val):
        raise ValueError("validation sequence and target lengths differ")
    if not set(np.unique(dir_fit)).issubset({0.0, 1.0}) or not set(np.unique(dir_val)).issubset(
        {0.0, 1.0}
    ):
        raise ValueError("direction labels must be 0 or 1")

    n_fit, seq_len, market_features = market_fit.shape
    sentiment_features = sentiment_fit.shape[2]
    market_scaler = _fit_branch_scaler(market_fit)
    sentiment_scaler = _fit_branch_scaler(sentiment_fit)

    def _scale(scaler: StandardScaler, array: np.ndarray) -> np.ndarray:
        return scaler.transform(array.reshape(-1, array.shape[-1])).reshape(array.shape)

    market_fit_scaled = _scale(market_scaler, market_fit)
    market_val_scaled = _scale(market_scaler, market_val)
    market_test_scaled = _scale(market_scaler, market_test)
    sentiment_fit_scaled = _scale(sentiment_scaler, sentiment_fit)
    sentiment_val_scaled = _scale(sentiment_scaler, sentiment_val)
    sentiment_test_scaled = _scale(sentiment_scaler, sentiment_test)
    market_cal_scaled = (
        _scale(market_scaler, market_cal) if market_cal is not None else None
    )
    sentiment_cal_scaled = (
        _scale(sentiment_scaler, sentiment_cal) if sentiment_cal is not None else None
    )

    target_mean = float(np.mean(ret_fit))
    target_std = float(np.std(ret_fit))
    if not np.isfinite(target_std) or target_std < 1e-12:
        target_std = 1.0
    ret_fit_scaled = (ret_fit - target_mean) / target_std
    ret_val_scaled = (ret_val - target_mean) / target_std

    torch.set_num_threads(1)
    set_seed(int(seed))
    model = _build_crsf_net(market_features, sentiment_features, cfg)
    optimizer = torch.optim.Adam(model.parameters(), lr=float(cfg.learning_rate))
    huber = nn.HuberLoss(delta=float(cfg.huber_delta))
    bce = nn.BCEWithLogitsLoss()

    fit_market = torch.tensor(market_fit_scaled, dtype=torch.float32)
    fit_sentiment = torch.tensor(sentiment_fit_scaled, dtype=torch.float32)
    fit_regime = torch.tensor(reg_fit, dtype=torch.long)
    fit_ret = torch.tensor(ret_fit_scaled, dtype=torch.float32)
    fit_dir = torch.tensor(dir_fit, dtype=torch.float32)
    val_market = torch.tensor(market_val_scaled, dtype=torch.float32)
    val_sentiment = torch.tensor(sentiment_val_scaled, dtype=torch.float32)
    val_regime = torch.tensor(reg_val, dtype=torch.long)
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
    for epoch in range(1, int(cfg.max_epochs) + 1):
        model.train()
        permutation = torch.randperm(n_fit, generator=generator)
        for start in range(0, n_fit, batch_size):
            indices = permutation[start : start + batch_size]
            optimizer.zero_grad()
            predicted_return, logits, _ = model(
                fit_market[indices], fit_sentiment[indices], fit_regime[indices]
            )
            loss = huber(predicted_return, fit_ret[indices]) + bce(logits, fit_dir[indices])
            loss.backward()
            optimizer.step()
        epochs_run = epoch
        model.eval()
        with torch.no_grad():
            val_predicted_return, val_logits, _ = model(val_market, val_sentiment, val_regime)
            val_loss = float(
                (huber(val_predicted_return, val_ret) + bce(val_logits, val_dir)).item()
            )
        if not np.isfinite(val_loss):
            raise RuntimeError("crsf_net produced a non-finite validation loss")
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
        raise RuntimeError("crsf_net training did not produce a model state")
    model.load_state_dict(best_state)
    model.eval()

    def _predict(
        market: np.ndarray, sentiment: np.ndarray, regime: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        market_tensor = torch.tensor(market, dtype=torch.float32)
        sentiment_tensor = torch.tensor(sentiment, dtype=torch.float32)
        regime_tensor = torch.tensor(regime, dtype=torch.long)
        with torch.no_grad():
            predicted_scaled, logits, gate = model(market_tensor, sentiment_tensor, regime_tensor)
            returns = (
                predicted_scaled.detach().cpu().numpy().astype(float) * target_std
                + target_mean
            )
            probabilities = torch.sigmoid(logits).detach().cpu().numpy().astype(float)
            gates = gate.detach().cpu().numpy().astype(float)
        return returns, probabilities, gates

    y_hat, p_up, gate_test = _predict(market_test_scaled, sentiment_test_scaled, reg_test)
    _, validation_p_up, gate_val = _predict(
        market_val_scaled, sentiment_val_scaled, reg_val
    )
    if market_cal_scaled is not None and sentiment_cal_scaled is not None and reg_cal is not None:
        calibration_y_hat, _, _ = _predict(
            market_cal_scaled, sentiment_cal_scaled, reg_cal
        )
    else:
        calibration_y_hat = None
    p_up = np.clip(p_up, 0.0, 1.0)
    validation_p_up = np.clip(validation_p_up, 0.0, 1.0)
    if (
        not np.isfinite(y_hat).all()
        or not np.isfinite(p_up).all()
        or not np.isfinite(gate_test).all()
        or not np.isfinite(gate_val).all()
        or (
            calibration_y_hat is not None
            and not np.isfinite(calibration_y_hat).all()
        )
    ):
        raise RuntimeError("crsf_net produced non-finite predictions")

    details: dict[str, Any] = {
        "architecture": "two_branch_gru_regime_gate",
        "gate": "sigmoid_linear_on_h_market_h_sentiment_regime_onehot",
        "epochs_run": int(epochs_run),
        "best_epoch": int(best_epoch),
        "best_val_loss": float(best_loss),
        "n_fit": int(n_fit),
        "n_val": int(len(ret_val)),
        "n_test": int(len(market_test)),
        "sequence_length": int(seq_len),
        "n_features": int(market_features + sentiment_features),
        "n_features_market": int(market_features),
        "n_features_sentiment": int(sentiment_features),
        "target_mean": float(target_mean),
        "target_std": float(target_std),
        "hidden_size": int(cfg.hidden_size),
        "num_layers": int(cfg.num_layers),
        "gate_mean_test": float(np.mean(gate_test)),
        "gate_mean_validation": float(np.mean(gate_val)),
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
