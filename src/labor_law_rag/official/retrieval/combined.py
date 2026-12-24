"""Chấm test gộp cho corpus v2: xếp hạng một lần cho mỗi câu, áp mask và gold của từng tập sau (23/11/2026).

Ba tập `dev_b`, `test_b`, `eval_full` chồng nhau (`dev_b` và `test_b` nằm trọn trong `eval_full`; 4.347 lượt chấm nhưng chỉ có
2.792 câu khác nhau). Xếp hạng thô của một câu (top `UNIT_DEPTH` unit, bỏ unit hết hiệu lực tại ngày hỏi, gộp theo Điều) không
phụ thuộc tập; chỉ mask và gold khác nhau giữa các tập. Bỏ Điều bị mask khỏi danh sách đã gộp cho kết quả giống hệt lọc mask
trước khi gộp (bỏ một phần tử không đổi thứ tự xuất hiện đầu tiên của các phần tử còn lại), nên một xếp hạng dùng cho cả ba tập.

Cách tính điểm giữ nguyên `scripts/official_v2/retrieval/eval_retrieval.py`: Recall@k cấp Điều (k = 10, 100, 150), cột "credited" coi
Điều gần trùng văn bản của Điều gold (`article_equiv.jsonl`) là đúng, khoảng tin cậy bootstrap theo câu seed 7.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Iterable, Mapping, Sequence

from labor_law_rag.official.evaluation.evaluate import bootstrap_ci, rrf

from .ranking import live_articles

# độ sâu unit lấy trước khi lọc hiệu lực và gộp Điều; phải bằng UNIT_DEPTH của scripts/official_v2/retrieval/eval_retrieval.py
UNIT_DEPTH = 2000
KS = (10, 100, 150)
BOOTSTRAP_SEED = 7
PAIRED_BOOTS = 2000
B_PRE = 100  # tổng ứng viên trước reranker (proposal mục 2.2 và 2.3)
GRAPH_SEED_K = 20  # số Điều đầu xếp hạng làm hạt giống văn bản cho đồ thị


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


def graph_seeds(ranked: Sequence[str], seed_k: int = GRAPH_SEED_K) -> dict[str, float]:
    """Văn bản hạt giống từ `seed_k` Điều đầu: điểm giảm theo thứ tự xuất hiện đầu tiên của văn bản (như `eval_retrieval.py`)."""
    seeds: dict[str, float] = {}
    for art in ranked[:seed_k]:
        doc = art.split(":")[0]
        seeds[doc] = max(seeds.get(doc, 0.0), 1.0 / (1 + len(seeds)))
    return seeds


def graph_extend(
    ranked: Sequence[str], candidates: Iterable[str], extras: int, budget: int = B_PRE
) -> list[str]:
    """C1 rút gọn dưới ngân sách `budget` Điều: `extras` Điều từ văn bản láng giềng thay các hạt giống điểm thấp.

    `candidates` là Điều của văn bản láng giềng theo thứ tự ưu tiên (đã bỏ mask và unit hết hiệu lực). Đầu ra giữ
    `budget - extras` Điều đầu của `ranked`, thêm tối đa `extras` ứng viên chưa có trong phần giữ, rồi phần còn lại của `ranked`
    (không trùng) để Recall@150 vẫn xác định. Top-10 không đổi khi `budget - extras >= 10`.
    """
    if not 0 <= extras <= budget:
        raise ValueError("extras phải nằm trong [0, budget]")
    kept = list(ranked[: budget - extras])
    taken = set(kept)
    added: list[str] = []
    for art in candidates:
        if len(added) >= extras:
            break
        if art not in taken:
            added.append(art)
            taken.add(art)
    return kept + added + [a for a in ranked[budget - extras :] if a not in taken]


def extend_budget(
    ranked: Sequence[str], groups: Sequence[tuple[Iterable[str], int]], budget: int = B_PRE
) -> list[str]:
    """Như `graph_extend` nhưng nhiều nhóm ứng viên: giữ `budget - tổng extras` Điều đầu của `ranked`, thêm lần lượt tối đa `extras`
    ứng viên chưa có của từng nhóm (theo thứ tự nhóm), rồi phần còn lại của `ranked` (không trùng)."""
    total = sum(extras for _, extras in groups)
    if any(extras < 0 for _, extras in groups) or total > budget:
        raise ValueError("extras phải không âm và tổng không vượt budget")
    out = list(ranked[: budget - total])
    taken = set(out)
    for candidates, extras in groups:
        added = 0
        for art in candidates:
            if added >= extras:
                break
            if art not in taken:
                out.append(art)
                taken.add(art)
                added += 1
    return out + [a for a in ranked[budget - total :] if a not in taken]


def amend_candidates(
    ranked: Sequence[str], links: Mapping[str, set[str]], seed_k: int = GRAPH_SEED_K
) -> list[str]:
    """Điều nối với `seed_k` Điều đầu qua cạnh sửa đổi (hai chiều), theo thứ tự hạng của hạt giống; chưa lọc hiệu lực và mask."""
    seen: set[str] = set(ranked[:seed_k])
    out: list[str] = []
    for art in ranked[:seed_k]:
        for other in sorted(links.get(art, ())):
            if other not in seen:
                seen.add(other)
                out.append(other)
    return out
