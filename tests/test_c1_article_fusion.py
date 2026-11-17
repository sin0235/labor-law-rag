"""RRF cấp Điều của C1 (`seed_fusion="article"`): khóa gộp, thứ hạng kênh theo Điều, unit đại diện và tham số."""

import pytest

from labor_law_rag.retrieval._ranking import article_rrf
from labor_law_rag.retrieval.c1_pipeline import (
    C1Pipeline,
    C1PipelineError,
    _article_items,
    _hybrid_extension,
)


def hit(channel, rank, source):
    return {"channel": channel, "rank": rank, "source_entity_id": source, "row_id": rank}


def row(source, path, number="45/2019/QH14", unit_type="PROVISION_VERSION"):
    return {
        "source_entity_id": source,
        "unit_type": unit_type,
        "document": {"number": number},
        "structure": {"path": path},
    }


def test_article_items_follow_scorer_rule():
    items = _article_items(
        [
            row("a1", ["CHAPTER:I", "ARTICLE:4"]),
            row("a1-k1", ["CHAPTER:I", "ARTICLE:4", "CLAUSE:1"]),
            row("appendix", ["APPENDIX:I", "ARTICLE:1"]),
            row("support", ["ARTICLE:5"], unit_type="SUPPORT_SPAN"),
            row("no-article", ["CHAPTER:I"]),
        ]
    )
    assert items["a1"] == items["a1-k1"] == "45/2019/qh14::article:4"
    # Điều trong phụ lục, unit hỗ trợ và unit không thuộc Điều giữ một vị trí riêng.
    assert items["appendix"] == "source:appendix"
    assert items["support"] == "source:support"
    assert items["no-article"] == "source:no-article"


def test_article_rrf_ranks_articles_per_channel_and_picks_best_unit():
    items = {"a-k1": "A", "a-k2": "A", "b": "B", "c": "C"}
    exact = []
    # Dense: A chiếm hạng 1-2 bằng hai Khoản, nhưng ở cấp Điều A hạng 1, B hạng 2.
    dense = [hit("dense", 1, "a-k1"), hit("dense", 2, "a-k2"), hit("dense", 3, "b")]
    bm25 = [hit("bm25", 1, "c"), hit("bm25", 2, "a-k2")]
    ranked = article_rrf((exact, dense, bm25), items)
    assert [r["article_item"] for r in ranked] == ["A", "B", "C"]
    a, b, c = ranked
    assert a["score"] == pytest.approx(2 / 61 + 1 / 62)
    assert b["score"] == pytest.approx(2 / 62)
    assert c["score"] == pytest.approx(1 / 61)
    # Đại diện A: a-k2 có RRF cấp unit 2/62 + 1/62 cao hơn a-k1 2/61.
    assert a["source_entity_id"] == "a-k2"
    assert a["channel_hits"]["dense"]["rank"] == 2 and a["channel_hits"]["bm25"]["rank"] == 2
    assert a["article_channel_ranks"] == {"bm25": 2, "dense": 1}
    assert [r["rank"] for r in ranked] == [1, 2, 3]


def test_article_rrf_rejects_broken_channel_lists():
    items = {"a": "A", "b": "B"}
    with pytest.raises(ValueError):
        article_rrf(([], [hit("dense", 2, "a")], []), items)
    with pytest.raises(ValueError):
        article_rrf(([], [hit("dense", 1, "a"), hit("dense", 2, "a")], []), items)
    with pytest.raises(ValueError):
        article_rrf(([], [hit("dense", 1, "missing")], []), items)


@pytest.mark.parametrize(
    ("seed_fusion", "channel_depth"),
    [
        ("unit", 500),
        ("article", 99),
        ("article", 5001),
        ("chunk", 100),
        ("article", 500.0),
        ("hybrid", 99),
        ("hybrid", 5001),
    ],
)
def test_seed_fusion_parameters_are_validated_before_loading(seed_fusion, channel_depth):
    with pytest.raises(C1PipelineError):
        C1Pipeline("/nonexistent", seed_fusion=seed_fusion, channel_depth=channel_depth)


def test_hybrid_extension_skips_articles_covered_by_seeds_and_ranks_after_them():
    items = {"a-k1": "A", "a-k2": "A", "b": "B", "c": "C", "d": "D", "e": "E"}
    exact, bm25 = [], [hit("bm25", 1, "c"), hit("bm25", 2, "b"), hit("bm25", 3, "a-k1")]
    dense = [hit("dense", 1, "a-k2"), hit("dense", 2, "d"), hit("dense", 3, "e")]
    ranked = article_rrf((exact, dense, bm25), items)
    seeds = ["a-k1", "c"]  # seed cấp unit đã phủ Điều A và C
    extension = _hybrid_extension(seeds, ranked, items, 2, start_rank=3)
    assert [c["article_item"] for c in extension] == [
        item for item in (r["article_item"] for r in ranked) if item not in {"A", "C"}
    ][:2]
    assert {c["article_item"] for c in extension}.isdisjoint({"A", "C"})
    assert [c["rank"] for c in extension] == [3, 4]
    # Không sửa danh sách đầu vào.
    assert [r["rank"] for r in ranked] == list(range(1, len(ranked) + 1))


def test_hybrid_extension_stops_at_limit_and_handles_no_new_articles():
    items = {"x": "X", "y": "Y"}
    ranked = article_rrf(([], [hit("dense", 1, "x"), hit("dense", 2, "y")], []), items)
    assert _hybrid_extension(["x", "y"], ranked, items, 5, start_rank=3) == []
    assert len(_hybrid_extension([], ranked, items, 1, start_rank=1)) == 1
