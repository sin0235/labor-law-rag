"""Khóa chọn checkpoint đo đúng thước đo của panel: recall@10 cấp Điều trước rerank của C1, trên dev OFFICIAL.

Panel chấm danh sách RRF của C1 (`retrieval/_ranking.weighted_rrf`): exact-reference, dense và BM25 mỗi kênh lấy
tối đa 100 hit chỉ trong các row eligible tại `legal_as_of` (ngày đăng Q&A), gộp theo source entity, rồi RRF có trọng
số exact 3, dense 2, BM25 1 với k=60. Exact, BM25 và tập eligible không phụ thuộc model dense, nên được tính sẵn một
lần bằng runtime C1 v49 (kernel CPU `tlcn-dev-pipeline-precompute-v1`) và ghi vào file dev pipeline. Trong lúc train,
module này chỉ thay kênh dense bằng điểm của model đang train rồi gộp lại đúng như C1 và chấm như
`score_replay.py` (Điều lặp bỏ, unit không có Điều giữ một vị trí).

Không import code retrieval để payload kernel train nhỏ; `tests/test_pipeline_dev.py` đối chiếu hàm gộp và hàm chấm
ở đây với `retrieval/_ranking._fuse_ranked_channels` và `evaluation/source_runtime._retrieval_keys`.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

RRF_K = 60
WEIGHTS = {"exact_reference": 3.0, "dense": 2.0, "bm25": 1.0}
CHANNEL_LIMIT = 100
FUSED_LIMIT = 100
SCHEMA = 1


class DevPipelineError(ValueError):
    """File dev pipeline không khớp corpus, metadata hoặc câu dev của lượt train."""


@dataclass(frozen=True)
class PipelineQuery:
    query_id: str
    text_sha256: str
    legal_as_of: str
    # Cột corpus (thứ tự `Corpus.unit_ids`) của các row eligible; rỗng khi C1 dừng trước RRF.
    eligible: np.ndarray
    exact: tuple[tuple[str, int], ...]
    bm25: tuple[tuple[str, int], ...]
    gold: frozenset[str]
    # Lượt C1 v49 với BGE-M3 gốc, dùng để kiểm proxy ở bước 0.
    base_dense: tuple[str, ...]
    base_keys: tuple[str | None, ...]


@dataclass(frozen=True)
class DevPipeline:
    queries: tuple[PipelineQuery, ...]
    # Theo cột corpus: source entity và khóa Điều của scorer (None: unit không có Điều).
    unit_source: tuple[str, ...]
    unit_key: tuple[str | None, ...]
    source_order: np.ndarray
    sha256: str

    @property
    def min_gain(self) -> float:
        """Một câu dev: mức tăng nhỏ nhất có ý nghĩa của recall@10 trung bình."""
        return 1.0 / len(self.queries)


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_dev_pipeline(
    path: Path, unit_ids: list[str], meta: dict[str, dict], texts: dict[str, str]
) -> DevPipeline:
    """Nạp file dev pipeline và kiểm khớp corpus của trainer (`unit_ids` theo cột, `meta` theo unit_id) và
    câu dev (`texts`: query_id -> câu hỏi trong file pairs)."""
    raw = path.read_bytes()
    data = json.loads(raw)
    if data.get("schema") != SCHEMA:
        raise DevPipelineError(f"schema dev pipeline {data.get('schema')} không hỗ trợ")
    column = {uid: j for j, uid in enumerate(unit_ids)}
    keys = data["unit_article_key"]
    if set(keys) != set(column):
        raise DevPipelineError("unit_article_key không cùng tập unit với corpus")
    unit_source = tuple(meta[uid]["source_entity_id"] for uid in unit_ids)
    by_row = {meta[uid]["row_id"]: column[uid] for uid in unit_ids}
    if len(by_row) != len(unit_ids) or len(set(unit_source)) != len(unit_ids):
        raise DevPipelineError("cần đúng một row và một source entity cho mỗi unit")
    queries = []
    for row in data["queries"]:
        qid = row["query_id"]
        if qid not in texts:
            raise DevPipelineError(f"câu dev pipeline không có trong dev của file pairs: {qid}")
        if text_sha256(texts[qid]) != row["text_sha256"]:
            raise DevPipelineError(f"câu hỏi khác lúc tiền tính: {qid}")
        eligible = np.array(sorted(by_row[r] for r in row["eligible_row_ids"]), dtype=np.int64)
        queries.append(
            PipelineQuery(
                qid,
                row["text_sha256"],
                row["legal_as_of"],
                eligible,
                tuple((s, int(r)) for s, r in row["exact"]),
                tuple((s, int(r)) for s, r in row["bm25"]),
                frozenset(row["gold"]),
                tuple(row["base_dense"]),
                tuple(row["base_pre_rerank_keys"]),
            )
        )
    if not queries:
        raise DevPipelineError("file dev pipeline không có câu nào")
    rank = {source: i for i, source in enumerate(sorted(unit_source))}
    return DevPipeline(
        tuple(queries),
        unit_source,
        tuple(keys[uid] for uid in unit_ids),
        np.array([rank[source] for source in unit_source], dtype=np.int64),
        hashlib.sha256(raw).hexdigest(),
    )


def dense_channel(
    scores: np.ndarray, eligible: np.ndarray, unit_source: tuple[str, ...], source_order: np.ndarray
) -> list[tuple[str, int]]:
    """Hit dense như `DenseRetriever.retrieve`: chỉ row eligible, xếp (-điểm, source_entity_id), tối đa 100.

    `source_order[j]` là thứ hạng chuỗi source entity của cột j, để hòa điểm xếp đúng như C1."""
    if not len(eligible):
        return []
    order = np.lexsort((source_order[eligible], -scores[eligible].astype(np.float64)))
    return [(unit_source[eligible[i]], rank) for rank, i in enumerate(order[:CHANNEL_LIMIT], 1)]


def fuse(
    exact: tuple[tuple[str, int], ...] | list,
    dense: tuple[tuple[str, int], ...] | list,
    bm25: tuple[tuple[str, int], ...] | list,
) -> list[str]:
    """Source entity theo thứ tự RRF có trọng số của C1, tối đa 100 (như `weighted_rrf(..., limit=100)`)."""
    scores: dict[str, float] = {}
    for channel, hits in (("exact_reference", exact), ("dense", dense), ("bm25", bm25)):
        for source, rank in hits:
            scores[source] = scores.get(source, 0.0) + WEIGHTS[channel] / (RRF_K + rank)
    ordered = sorted((s for s, v in scores.items() if v > 0), key=lambda s: (-scores[s], s))
    return ordered[:FUSED_LIMIT]


def recall_at_10(keys: list[str | None] | tuple, gold: frozenset[str]) -> float:
    """recall@10 của `score_replay.score`: Điều lặp bỏ, unit không có Điều (None) giữ một vị trí."""
    if not gold:
        raise DevPipelineError("gold rỗng")
    seen, slots = set(), []
    for key in keys:
        if key is None:
            slots.append(None)
        elif key not in seen:
            seen.add(key)
            slots.append(key)
    return len({k for k in slots[:10] if k is not None} & gold) / len(gold)


def evaluate(pipeline: DevPipeline, scores: np.ndarray) -> dict[str, float]:
    """`scores[i, j]`: cosine (max qua window) của câu i trong `pipeline.queries` với unit cột j.

    Trả recall@10 trung bình (khóa chọn), recall@10 của kênh dense trong tập eligible, số câu, và độ trùng
    top 100 dense với lượt C1 gốc (chỉ có nghĩa ở bước 0 khi model là BGE-M3 gốc; vắng khi file không có lượt đó).
    """
    source_key = dict(zip(pipeline.unit_source, pipeline.unit_key, strict=True))
    recalls, dense_recalls, overlaps, base_recalls = [], [], [], []
    for i, query in enumerate(pipeline.queries):
        dense = dense_channel(
            scores[i], query.eligible, pipeline.unit_source, pipeline.source_order
        )
        fused = fuse(query.exact, dense, query.bm25)
        recalls.append(recall_at_10([source_key[s] for s in fused], query.gold))
        dense_recalls.append(recall_at_10([source_key[s] for s, _ in dense], query.gold))
        base_recalls.append(recall_at_10(query.base_keys, query.gold))
        if query.base_dense:
            overlaps.append(
                len({s for s, _ in dense} & set(query.base_dense)) / len(query.base_dense)
            )
    values = {
        "pipeline_recall@10": float(np.mean(recalls)),
        "pipeline_dense_recall@10": float(np.mean(dense_recalls)),
        "c1_base_recall@10": float(np.mean(base_recalls)),
        "n": float(len(recalls)),
    }
    if overlaps:  # log metric không nhận NaN, nên bỏ khóa khi file không có lượt dense gốc
        values["base_dense_overlap@100"] = float(np.mean(overlaps))
    return values
