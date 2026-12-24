"""Chấm tập Điều được đưa vào context (26/11/2026).

Khác Recall@k: số Điều không cố định mà do ngân sách token quyết định. `complete` bằng 1 khi mọi Điều gold có mặt.
Cột "credited" tính cả Điều tương đương của gold, cùng cách như `combined.score_ranking`. Chỉ số này đo khả năng
đưa căn cứ vào context, không đo chất lượng câu trả lời.
"""

from __future__ import annotations

import collections
from collections.abc import Iterable, Mapping, Sequence

from labor_law_rag.official.retrieval.combined import paired_diff, summarize


def score_context(
    selected: Sequence[str],
    gold: Iterable[str],
    neighbors: Mapping[str, set[str]] | None = None,
) -> dict[str, float]:
    gold = set(gold)
    if not gold:
        raise ValueError("gold rỗng")
    chosen = set(selected)
    hit = len(gold & chosen)
    out = {
        "recall": hit / len(gold),
        "complete": float(hit == len(gold)),
        "n_articles": float(len(chosen)),
    }
    if neighbors is not None:
        credited = sum(1 for g in gold if g in chosen or neighbors.get(g, set()) & chosen)
        out["recall credited"] = credited / len(gold)
        out["complete credited"] = float(credited == len(gold))
    return out


def evaluate_contexts(per_query: Sequence[Mapping], baseline: str) -> dict:
    """Trung bình và CI 95% theo câu, bảng theo stratum, hiệu ghép cặp của mỗi policy so baseline."""
    if not per_query:
        raise ValueError("không có câu nào để chấm")
    ids = [row["query_id"] for row in per_query]
    if len(set(ids)) != len(ids):
        raise ValueError("query_id lặp")
    shape = {p: set(m) for p, m in per_query[0]["policies"].items()}
    if baseline not in shape:
        raise ValueError(f"thiếu baseline {baseline}")
    if any(metrics != shape[baseline] for metrics in shape.values()):
        raise ValueError("các policy khác tập metric")
    for row in per_query:
        if {p: set(m) for p, m in row["policies"].items()} != shape:
            raise ValueError(f"{row['query_id']}: khác tập policy hoặc metric")
    metrics = list(per_query[0]["policies"][baseline])

    def column(rows: Sequence[Mapping], policy: str, metric: str) -> list[float]:
        return [row["policies"][policy][metric] for row in rows]

    strata = collections.defaultdict(list)
    for row in per_query:
        strata[row["stratum"]].append(row)
    return {
        "n": len(per_query),
        "overall": {p: summarize({m: column(per_query, p, m) for m in metrics}) for p in shape},
        "strata": {
            name: {
                "n": len(rows),
                **{p: {m: sum(column(rows, p, m)) / len(rows) for m in metrics} for p in shape},
            }
            for name, rows in sorted(strata.items())
        },
        "pairs": {
            f"{p}:{baseline}": {
                m: paired_diff(column(per_query, p, m), column(per_query, baseline, m))
                for m in metrics
            }
            for p in shape
            if p != baseline
        },
    }
