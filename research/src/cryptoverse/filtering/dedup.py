"""Near-duplicate clustering with TF-IDF cosine similarity."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer


class _UnionFind:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))

    def find(self, item: int) -> int:
        while self._parent[item] != item:
            self._parent[item] = self._parent[self._parent[item]]
            item = self._parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        root_left = self.find(left)
        root_right = self.find(right)
        if root_left != root_right:
            self._parent[root_right] = root_left


def _cluster_group(texts: list[str], theta: float, next_cluster: int) -> tuple[list[str], list[int], int]:
    size = len(texts)
    union_find = _UnionFind(size)
    if size > 1:
        non_empty = [text if text.strip() else " " for text in texts]
        try:
            vectors = TfidfVectorizer(
                lowercase=True,
                stop_words="english",
                ngram_range=(1, 2),
            ).fit_transform(non_empty)
            similarity = (vectors @ vectors.T).toarray()
            rows, cols = np.where(np.triu(similarity, k=1) >= float(theta))
            for row, col in zip(rows.tolist(), cols.tolist(), strict=False):
                union_find.union(row, col)
        except ValueError:
            # Empty vocabulary (for example only stop words): every post is a singleton.
            pass

    components: dict[int, list[int]] = {}
    for index in range(size):
        components.setdefault(union_find.find(index), []).append(index)

    cluster_ids = [""] * size
    cluster_sizes = [0] * size
    ordered_components = sorted(components.values(), key=lambda members: min(members))
    for members in ordered_components:
        cluster_id = f"cluster-{next_cluster:06d}"
        next_cluster += 1
        for member in members:
            cluster_ids[member] = cluster_id
            cluster_sizes[member] = len(members)
    return cluster_ids, cluster_sizes, next_cluster


def cluster_duplicates(posts: pd.DataFrame, theta: float) -> pd.DataFrame:
    """Return cluster_id, cluster_size and novelty (1 / cluster_size) per post.

    Clustering is done within each (source_type, coin) group when those columns
    exist, so the same article assigned to two coins is not counted as a
    duplicate of itself. Clusters are connected components of the graph whose
    edges have TF-IDF cosine similarity >= theta.
    """
    if not 0.0 < float(theta) <= 1.0:
        raise ValueError("theta must be in (0, 1]")
    if "text" not in posts.columns:
        raise ValueError("posts are missing column: text")

    result = pd.DataFrame(
        {
            "cluster_id": pd.Series(index=posts.index, dtype="object"),
            "cluster_size": pd.Series(index=posts.index, dtype="int64"),
            "novelty": pd.Series(index=posts.index, dtype="float64"),
        }
    )
    if posts.empty:
        return result

    group_columns = [column for column in ("source_type", "coin") if column in posts.columns]
    grouped = posts.groupby(group_columns, sort=False, dropna=False) if group_columns else [(None, posts)]
    next_cluster = 1
    for _, group in grouped:
        texts = group["text"].fillna("").astype(str).tolist()
        cluster_ids, cluster_sizes, next_cluster = _cluster_group(texts, float(theta), next_cluster)
        group_index = group.index
        result.loc[group_index, "cluster_id"] = cluster_ids
        result.loc[group_index, "cluster_size"] = cluster_sizes
        result.loc[group_index, "novelty"] = [1.0 / size for size in cluster_sizes]
    result["cluster_size"] = result["cluster_size"].astype(int)
    return result
