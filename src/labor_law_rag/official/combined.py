"""Chấm test gộp cho corpus v2: xếp hạng một lần cho mỗi câu, áp mask và gold của từng tập sau (23/11/2026).

Ba tập `dev_b`, `test_b`, `eval_full` chồng nhau (`dev_b` và `test_b` nằm trọn trong `eval_full`; 4.347 lượt chấm nhưng chỉ có
2.792 câu khác nhau). Xếp hạng thô của một câu (top `UNIT_DEPTH` unit, bỏ unit hết hiệu lực tại ngày hỏi, gộp theo Điều) không
phụ thuộc tập; chỉ mask và gold khác nhau giữa các tập. Bỏ Điều bị mask khỏi danh sách đã gộp cho kết quả giống hệt lọc mask
trước khi gộp (bỏ một phần tử không đổi thứ tự xuất hiện đầu tiên của các phần tử còn lại), nên một xếp hạng dùng cho cả ba tập.

Cách tính điểm giữ nguyên `scripts/official_v2/eval_retrieval.py`: Recall@k cấp Điều (k = 10, 100, 150), cột "credited" coi
Điều gần trùng văn bản của Điều gold (`article_equiv.jsonl`) là đúng, khoảng tin cậy bootstrap theo câu seed 7.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Iterable, Mapping, Sequence

from .evaluate import bootstrap_ci, rrf
from .ranking import live_articles

# độ sâu unit lấy trước khi lọc hiệu lực và gộp Điều; phải bằng UNIT_DEPTH của scripts/official_v2/eval_retrieval.py
UNIT_DEPTH = 2000
KS = (10, 100, 150)
BOOTSTRAP_SEED = 7
PAIRED_BOOTS = 2000


def article_key(unit_id: str) -> str:
    """`doc:article:1~2#0` -> `doc:1~2`: khóa Điều như gold của `datasets/` (`doc_id:label`)."""
    provision = unit_id.split("#", 1)[0]
    doc, _, rest = provision.partition(":")
    return f"{doc}:{rest.split(':', 1)[1]}"


def rank_articles(
    unit_ids: Iterable[str],
    article_of: Mapping[str, str],
    validity_of: Mapping[str, dict],
    query_time: str | None,
    filter_validity: bool = True,
) -> list[str]:
    """Điều theo thứ tự xuất hiện đầu tiên, bỏ unit hết hiệu lực tại `query_time`, KHÔNG mask (mask áp sau, theo tập).

    `filter_validity=False` dành cho hệ không có bộ lọc thời gian theo định nghĩa (B0); phải truyền tường minh và được ghi
    vào meta của xếp hạng, vì xếp hạng lọc và không lọc không được trộn trong cùng một bảng.
    """
    return live_articles(
        unit_ids, article_of, validity_of, query_time, filter_validity=filter_validity
    )


def unit_set_sha256(unit_ids: Iterable[str]) -> str:
    """Dấu vân tay tập unit_id (không phụ thuộc thứ tự): BM25 và dense phải xếp hạng trên cùng một tập unit."""
    digest = hashlib.sha256()
    for uid in sorted(unit_ids):
        digest.update(uid.encode("utf-8") + b"\n")
    return digest.hexdigest()


def fine_tuned_on_full(
    sets: Iterable[str], dense_tags: Iterable[str], untrained: Iterable[str]
) -> list[str]:
    """Các model dense bị chấm trên `eval_full` mà chưa khai là không huấn luyện trên Q&A.

    `eval_full` chứa câu train (trường `in_train`), nên chỉ hệ không huấn luyện trên Q&A (Q1, mốc không train của Q2) được
    chấm ở đó. Mặc định coi model là đã fine-tune; phải khai `untrained` tường minh để được chấm `eval_full`.
    """
    if "eval_full" not in set(sets):
        return []
    free = set(untrained)
    return [t for t in dense_tags if t not in free]


def drop_masked(ranked: Sequence[str], mask: Iterable[str]) -> list[str]:
    masked = set(mask)
    return [a for a in ranked if a not in masked]


def score_ranking(
    ranked: Sequence[str],
    gold: Iterable[str],
    neighbors: Mapping[str, set[str]],
    ks: Sequence[int] = KS,
) -> dict[str, float]:
    """Recall@k và Recall@k "credited" của một câu; `ranked` đã bỏ Điều bị mask."""
    gold = set(gold)
    out: dict[str, float] = {}
    for k in ks:
        top = set(ranked[:k])
        out[f"R@{k}"] = len(gold & top) / len(gold)
        out[f"R@{k} credited"] = sum(
            1 for g in gold if g in top or neighbors.get(g, set()) & top
        ) / len(gold)
    return out


def hybrid(bm25: Sequence[str], dense: Sequence[str]) -> list[str]:
    """RRF của hai xếp hạng đã bỏ mask, như `eval_retrieval.py`."""
    return rrf([bm25, dense])


def summarize(values: Mapping[str, Sequence[float]]) -> dict[str, dict[str, float]]:
    """Trung bình và khoảng tin cậy 95% bootstrap theo câu, seed 7 dùng chung một bộ sinh số cho cả tập như bản gốc."""
    rng = random.Random(BOOTSTRAP_SEED)
    out = {}
    for key, vals in values.items():
        mean, lo, hi = bootstrap_ci(list(vals), rng)
        out[key] = {"mean": mean, "lo": lo, "hi": hi, "n": len(vals)}
    return out


def paired_diff(
    a: Sequence[float], b: Sequence[float], seed: int = BOOTSTRAP_SEED
) -> dict[str, float]:
    """Chênh lệch trung bình a - b ghép cặp theo câu và khoảng tin cậy 95% bootstrap (percentile 2,5% và 97,5%)."""
    if len(a) != len(b):
        raise ValueError("hai chuỗi giá trị phải cùng số câu và cùng thứ tự")
    diff = [x - y for x, y in zip(a, b, strict=True)]
    rng = random.Random(seed)
    boots = sorted(sum(rng.choices(diff, k=len(diff))) / len(diff) for _ in range(PAIRED_BOOTS))
    lo, hi = boots[int(0.025 * PAIRED_BOOTS)], boots[int(0.975 * PAIRED_BOOTS) - 1]
    return {"diff": sum(diff) / len(diff), "lo": lo, "hi": hi, "n": len(diff)}
