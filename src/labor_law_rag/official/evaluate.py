"""Hàm đánh giá truy hồi dùng chung: RRF, Recall@k và MRR@10 cấp Điều, khoảng tin cậy bootstrap theo câu."""

from __future__ import annotations

import random
from collections.abc import Sequence

KS = (1, 5, 10, 100)


def rrf(runs: Sequence[Sequence], k: int = 60) -> list:
    """Hợp nhất nhiều xếp hạng bằng Reciprocal Rank Fusion."""
    score: dict = {}
    for ranking in runs:
        for rank, item in enumerate(ranking):
            score[item] = score.get(item, 0.0) + 1.0 / (k + rank + 1)
    return sorted(score, key=lambda x: -score[x])


def metrics(ranked: Sequence[Sequence[str]], gold: Sequence[set[str]]) -> dict[str, list[float]]:
    """Giá trị theo từng câu: R@1, R@5, R@10, R@100, MRR@10."""
    out: dict[str, list[float]] = {f"R@{k}": [] for k in KS} | {"MRR@10": []}
    for keys, g in zip(ranked, gold, strict=True):
        for k in KS:
            out[f"R@{k}"].append(len(g & set(keys[:k])) / len(g))
        out["MRR@10"].append(
            next((1.0 / (i + 1) for i, key in enumerate(keys[:10]) if key in g), 0.0)
        )
    return out


def bootstrap_ci(
    values: Sequence[float], rng: random.Random, n: int = 2000
) -> tuple[float, float, float]:
    """(trung bình, cận dưới, cận trên) 95% bootstrap theo câu."""
    mean = sum(values) / len(values)
    boots = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(n))
    return mean, boots[int(0.025 * n)], boots[int(0.975 * n) - 1]
