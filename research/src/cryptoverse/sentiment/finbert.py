"""FinBERT sentiment scoring with batching and a persistent post_id cache.

The real model (``ProsusAI/finbert``) is loaded lazily from the optional ``dl``
dependencies. Tests inject ``pipeline_factory`` so no model download or network
access is required.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

SCORE_COLUMNS = ["p_pos", "p_neu", "p_neg", "s", "c"]


class FinBertError(RuntimeError):
    """Raised when FinBERT cannot be loaded or returns malformed scores."""


def _default_pipeline_factory(model_name: str) -> Any:
    try:
        import torch
        from transformers import pipeline
    except ImportError as exc:
        raise FinBertError(
            "FinBERT dependencies are not installed; run `uv sync --extra dev --extra dl`"
        ) from exc
    device = 0 if torch.cuda.is_available() else -1
    return pipeline(
        "text-classification",
        model=model_name,
        tokenizer=model_name,
        top_k=None,
        device=device,
    )


def _scores_from_pipeline_output(output: Sequence[dict[str, Any]]) -> dict[str, float]:
    probabilities = {"positive": 0.0, "neutral": 0.0, "negative": 0.0}
    for item in output:
        if not isinstance(item, dict):
            raise FinBertError("FinBERT output item must be a mapping")
        label = str(item.get("label", "")).lower()
        if label not in probabilities:
            raise FinBertError(f"unexpected FinBERT label: {label!r}")
        probabilities[label] = float(item.get("score", 0.0))
    for label, value in probabilities.items():
        if not 0.0 <= value <= 1.0:
            raise FinBertError(f"FinBERT probability for {label} is outside [0, 1]: {value}")
    p_pos = probabilities["positive"]
    p_neu = probabilities["neutral"]
    p_neg = probabilities["negative"]
    return {
        "p_pos": p_pos,
        "p_neu": p_neu,
        "p_neg": p_neg,
        "s": p_pos - p_neg,
        "c": max(p_pos, p_neu, p_neg),
    }


class FinBertScorer:
    """Batch FinBERT scorer that caches results by raw post id."""

    def __init__(
        self,
        model_name: str = "ProsusAI/finbert",
        *,
        batch_size: int = 32,
        cache_path: Path | None = None,
        pipeline_factory: Callable[[str], Any] | None = None,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        self._model_name = model_name
        self._batch_size = int(batch_size)
        self._cache_path = Path(cache_path) if cache_path is not None else None
        self._pipeline_factory = pipeline_factory or _default_pipeline_factory
        self._pipeline: Any | None = None
        self._cache: dict[str, dict[str, float]] = self._load_cache()
        self._logger = logging.getLogger("cryptoverse.sentiment.finbert")

    def _load_cache(self) -> dict[str, dict[str, float]]:
        if self._cache_path is None or not self._cache_path.exists():
            return {}
        frame = pd.read_parquet(self._cache_path)
        if "post_id" not in frame.columns:
            raise ValueError(f"FinBERT cache is missing post_id column: {self._cache_path}")
        cache: dict[str, dict[str, float]] = {}
        for row in frame.to_dict("records"):
            post_id = str(row["post_id"])
            cache[post_id] = {column: float(row[column]) for column in SCORE_COLUMNS}
        return cache

    def _save_cache(self) -> None:
        if self._cache_path is None:
            return
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        rows = [{"post_id": post_id, **scores} for post_id, scores in sorted(self._cache.items())]
        frame = pd.DataFrame(rows, columns=["post_id", *SCORE_COLUMNS])
        frame.to_parquet(self._cache_path, index=False)

    def _get_pipeline(self) -> Any:
        if self._pipeline is None:
            self._pipeline = self._pipeline_factory(self._model_name)
        return self._pipeline

    def _score_batch(self, texts: list[str]) -> list[dict[str, float]]:
        pipeline = self._get_pipeline()
        output = pipeline(texts)
        if not isinstance(output, list) or len(output) != len(texts):
            raise FinBertError("FinBERT pipeline returned an unexpected number of results")
        scores: list[dict[str, float]] = []
        for item in output:
            if isinstance(item, dict):
                scores.append(_scores_from_pipeline_output([item]))
            elif isinstance(item, list):
                scores.append(_scores_from_pipeline_output(item))
            else:
                raise FinBertError("FinBERT pipeline returned a malformed result")
        return scores

    def score_texts(
        self,
        texts: Sequence[str],
        *,
        post_ids: Sequence[str] | None = None,
    ) -> pd.DataFrame:
        """Return p_pos, p_neu, p_neg, s, c for each text in input order."""
        text_list = list(texts)
        if post_ids is not None and len(post_ids) != len(text_list):
            raise ValueError("post_ids and texts must have the same length")
        if any(not str(text).strip() for text in text_list):
            raise ValueError("cannot score empty text")
        if not text_list:
            return pd.DataFrame(columns=SCORE_COLUMNS, dtype=float)

        id_list = [str(value) for value in post_ids] if post_ids is not None else [None] * len(text_list)
        results: list[dict[str, float] | None] = [None] * len(text_list)
        pending: list[int] = []
        for index, post_id in enumerate(id_list):
            if post_id is not None and post_id in self._cache:
                results[index] = self._cache[post_id]
            else:
                pending.append(index)

        for start in range(0, len(pending), self._batch_size):
            batch_indices = pending[start : start + self._batch_size]
            batch_texts = [text_list[index] for index in batch_indices]
            batch_scores = self._score_batch(batch_texts)
            for index, scores in zip(batch_indices, batch_scores, strict=True):
                results[index] = scores
                post_id = id_list[index]
                if post_id is not None:
                    self._cache[post_id] = scores

        if pending:
            self._save_cache()
        rows = [scores for scores in results if scores is not None]
        return pd.DataFrame(rows, columns=SCORE_COLUMNS)
