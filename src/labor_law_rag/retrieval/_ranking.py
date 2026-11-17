"""Tiện ích chung để xếp hạng seed từ từng kênh truy xuất."""

from __future__ import annotations

from collections.abc import Sequence
from math import isfinite

from labor_law_rag.retrieval.b0 import collapse_b0_window_hits

_RRF_CHANNELS = ("exact_reference", "dense", "bm25")
_RRF_K = 60


def rank_channel_hits(
    channel: str, scores: dict[int, float], metadata: list[dict], limit: int
) -> list[dict]:
    """Gộp cửa sổ theo source entity, rồi giới hạn và đánh rank ổn định."""
    by_unit_id = {row["unit_id"]: row for row in metadata}
    collapsed = collapse_b0_window_hits(
        [
            {
                "unit_id": metadata[row_id]["unit_id"],
                "source_entity_id": metadata[row_id]["source_entity_id"],
                "score": score,
            }
            for row_id, score in scores.items()
        ]
    )
    results = []
    for item in collapsed[:limit]:
        row = by_unit_id[item["best_window_unit_id"]]
        results.append(
            {
                "channel": channel,
                "rank": len(results) + 1,
                "row_id": row["row_id"],
                "unit_id": row["unit_id"],
                "source_entity_id": row["source_entity_id"],
                "score": item["score"],
            }
        )
    return results


def eligible_rows(value: set[int] | None, row_count: int, error_type: type[ValueError]) -> set[int]:
    """Kiểm tra row IDs được phép chấm điểm cho truy vấn hiện tại."""
    if value is None:
        return set(range(row_count))
    if not isinstance(value, set) or any(type(row_id) is not int for row_id in value):
        raise error_type("eligible_row_ids phải là set[int] hoặc None")
    if any(row_id < 0 or row_id >= row_count for row_id in value):
        raise error_type("eligible_row_ids có row_id ngoài metadata")
    return value


def validate_limit(limit: int, error_type: type[ValueError]) -> None:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise error_type("limit phải nằm trong khoảng 1..100")


def _validate_rrf_hits(channel: str, hits: Sequence[dict]) -> None:
    """Kiểm tra hit đã xếp hạng và gộp theo source entity của một kênh."""
    if not isinstance(hits, Sequence) or isinstance(hits, (str, bytes)):
        raise TypeError(f"{channel} hits must be a sequence")
    if len(hits) > 100:
        raise ValueError(f"{channel} hits exceed the 100-result limit")

    seen_source_ids: set[str] = set()
    for expected_rank, hit in enumerate(hits, start=1):
        if not isinstance(hit, dict):
            raise TypeError(f"{channel} hit must be an object")
        if hit.get("channel") != channel:
            raise ValueError(f"{channel} hit has a mismatched channel")
        if type(hit.get("rank")) is not int or hit["rank"] != expected_rank:
            raise ValueError(f"{channel} hit ranks must be continuous from 1")
        source_entity_id = hit.get("source_entity_id")
        if not isinstance(source_entity_id, str) or not source_entity_id:
            raise ValueError(f"{channel} hit is missing source_entity_id")
        if source_entity_id in seen_source_ids:
            raise ValueError(f"{channel} hits contain duplicate source_entity_id")
        seen_source_ids.add(source_entity_id)


def weighted_rrf(
    exact_hits: Sequence[dict],
    dense_hits: Sequence[dict],
    bm25_hits: Sequence[dict],
    *,
    weights: Sequence[float] = (3.0, 2.0, 1.0),
    limit: int = 100,
) -> list[dict]:
    """Hợp nhất thứ hạng ba kênh theo weighted Reciprocal Rank Fusion."""
    validate_limit(limit, ValueError)
    return rank_fusion_candidates(exact_hits, dense_hits, bm25_hits, weights=weights)[:limit]


def rank_fusion_candidates(
    exact_hits: Sequence[dict],
    dense_hits: Sequence[dict],
    bm25_hits: Sequence[dict],
    *,
    weights: Sequence[float] = (3.0, 2.0, 1.0),
) -> list[dict]:
    """Chấm hợp tối đa 300 hit để admission chọn trước giới hạn reranker 100."""
    if not isinstance(weights, Sequence) or isinstance(weights, (str, bytes)):
        raise TypeError("weights must be a sequence of three numbers")
    if len(weights) != len(_RRF_CHANNELS):
        raise ValueError("weights must contain one value per channel")

    checked_weights = []
    for weight in weights:
        if isinstance(weight, (bool, str, bytes)):
            raise TypeError("weights must be numeric")
        try:
            value = float(weight)
        except (TypeError, ValueError, OverflowError) as error:
            raise TypeError("weights must be numeric") from error
        if not isfinite(value) or value < 0:
            raise ValueError("weights must be finite and non-negative")
        checked_weights.append(value)
    if not any(checked_weights):
        raise ValueError("at least one weight must be positive")

    channel_hits = (exact_hits, dense_hits, bm25_hits)
    for channel, hits in zip(_RRF_CHANNELS, channel_hits, strict=True):
        _validate_rrf_hits(channel, hits)
    return _fuse_ranked_channels(channel_hits, checked_weights)


def article_rrf(
    channel_hits: Sequence[Sequence[dict]],
    item_of_source: dict[str, str],
    *,
    weights: Sequence[float] = (3.0, 2.0, 1.0),
) -> list[dict]:
    """RRF cấp Điều: mỗi kênh xếp Điều theo unit tốt nhất của Điều trong kênh đó, rồi gộp có trọng số.

    `channel_hits` theo thứ tự `_RRF_CHANNELS`, mỗi kênh đã xếp hạng liên tục từ 1 và gộp theo source entity (độ
    sâu không giới hạn 100). `item_of_source` ánh xạ source entity sang khóa gộp: khóa Điều, hoặc khóa riêng của
    unit không thuộc đúng một Điều để unit đó giữ một vị trí. Mỗi Điều được đại diện bằng unit có điểm RRF cấp unit
    cao nhất trong Điều (hòa thì source entity nhỏ hơn); `channel_hits` chỉ giữ hit của chính unit đại diện.
    """
    if len(channel_hits) != len(_RRF_CHANNELS) or len(weights) != len(_RRF_CHANNELS):
        raise ValueError("cần đúng một danh sách hit và một trọng số cho mỗi kênh")
    unit_scores: dict[str, float] = {}
    hits_by_source: dict[str, dict[str, dict]] = {}
    item_scores: dict[str, float] = {}
    item_channel_ranks: dict[str, dict[str, int]] = {}
    for channel, hits, weight in zip(_RRF_CHANNELS, channel_hits, weights, strict=True):
        seen_sources: set[str] = set()
        item_rank: dict[str, int] = {}
        for expected_rank, hit in enumerate(hits, start=1):
            source_id = hit.get("source_entity_id")
            if hit.get("channel") != channel or hit.get("rank") != expected_rank:
                raise ValueError(f"{channel} hit phải đúng kênh và rank liên tục từ 1")
            if source_id in seen_sources or source_id not in item_of_source:
                raise ValueError(f"{channel} hit trùng source hoặc thiếu khóa gộp: {source_id}")
            seen_sources.add(source_id)
            hits_by_source.setdefault(source_id, {})[channel] = hit
            if weight:
                unit_scores[source_id] = unit_scores.get(source_id, 0.0) + weight / (
                    _RRF_K + expected_rank
                )
            item_rank.setdefault(item_of_source[source_id], len(item_rank) + 1)
        for item, rank in item_rank.items():
            item_channel_ranks.setdefault(item, {})[channel] = rank
            if weight:
                item_scores[item] = item_scores.get(item, 0.0) + weight / (_RRF_K + rank)

    best_source: dict[str, str] = {}
    for source_id, score in unit_scores.items():
        item = item_of_source[source_id]
        current = best_source.get(item)
        if current is None or (-score, source_id) < (-unit_scores[current], current):
            best_source[item] = source_id
    ordered = sorted(
        (item for item, score in item_scores.items() if score > 0 and item in best_source),
        key=lambda item: (-item_scores[item], item),
    )
    return [
        {
            "source_entity_id": best_source[item],
            "rank": rank,
            "score": item_scores[item],
            "article_item": item,
            "article_channel_ranks": dict(sorted(item_channel_ranks[item].items())),
            "channel_hits": {
                channel: hits_by_source[best_source[item]].get(channel) for channel in _RRF_CHANNELS
            },
        }
        for rank, item in enumerate(ordered, start=1)
    ]


def _fuse_ranked_channels(channel_hits, weights=(3.0, 2.0, 1.0)):
    """Dùng cho hit đã kiểm mapping/rank; C1 giữ thêm phần sau top-k để graph discovery."""

    scores: dict[str, float] = {}
    hits_by_source: dict[str, dict[str, dict]] = {}
    for channel, hits, weight in zip(_RRF_CHANNELS, channel_hits, weights, strict=True):
        for hit in hits:
            source_entity_id = hit["source_entity_id"]
            hits_by_source.setdefault(source_entity_id, {})[channel] = hit
            if weight:
                scores[source_entity_id] = scores.get(source_entity_id, 0.0) + weight / (
                    _RRF_K + hit["rank"]
                )

    ordered_source_ids = sorted(
        (source_entity_id for source_entity_id, score in scores.items() if score > 0),
        key=lambda source_entity_id: (-scores[source_entity_id], source_entity_id),
    )
    return [
        {
            "source_entity_id": source_entity_id,
            "rank": rank,
            "score": scores[source_entity_id],
            "channel_hits": {
                channel: hits_by_source[source_entity_id].get(channel) for channel in _RRF_CHANNELS
            },
        }
        for rank, source_entity_id in enumerate(ordered_source_ids, start=1)
    ]
