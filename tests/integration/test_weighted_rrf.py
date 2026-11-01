import pytest

from labor_law_rag.retrieval import weighted_rrf
from labor_law_rag.retrieval._ranking import rank_fusion_candidates
from labor_law_rag.retrieval.b0 import collapse_b0_window_hits


def _hit(channel, rank, source_entity_id, score=0.5):
    return {
        "channel": channel,
        "rank": rank,
        "row_id": rank - 1,
        "unit_id": f"{source_entity_id}-unit",
        "source_entity_id": source_entity_id,
        "score": score,
    }


def test_weighted_rrf_fuses_ranks_and_preserves_original_channel_hits():
    exact = [_hit("exact_reference", 1, "a"), _hit("exact_reference", 2, "b")]
    dense = [_hit("dense", 1, "b"), _hit("dense", 2, "c"), _hit("dense", 3, "a")]
    bm25 = [_hit("bm25", 1, "c"), _hit("bm25", 2, "a")]

    results = weighted_rrf(exact, dense, bm25)

    assert [hit["source_entity_id"] for hit in results] == ["a", "b", "c"]
    assert [hit["rank"] for hit in results] == [1, 2, 3]
    assert [hit["score"] for hit in results] == pytest.approx(
        [3 / 61 + 2 / 63 + 1 / 62, 3 / 62 + 2 / 61, 2 / 62 + 1 / 61]
    )
    assert results[0]["channel_hits"] == {
        "exact_reference": exact[0],
        "dense": dense[2],
        "bm25": bm25[1],
    }


def test_weighted_rrf_changes_order_with_weights_and_breaks_ties_by_id():
    exact = [_hit("exact_reference", 1, "a")]
    dense = [_hit("dense", 1, "b")]

    assert [hit["source_entity_id"] for hit in weighted_rrf(exact, dense, [])] == ["a", "b"]
    reordered = weighted_rrf(exact, dense, [], weights=(1.0, 3.0, 0.0))
    assert [hit["source_entity_id"] for hit in reordered] == ["b", "a"]

    tied = weighted_rrf(exact, dense, [], weights=(1.0, 1.0, 0.0))
    assert [hit["source_entity_id"] for hit in tied] == ["a", "b"]
    assert weighted_rrf([], [], [_hit("bm25", 1, "c")], weights=(3.0, 2.0, 0.0)) == []


def test_weighted_rrf_counts_each_collapsed_b0_article_once_per_channel():
    collapsed = collapse_b0_window_hits(
        [
            {"unit_id": "a-window-1", "source_entity_id": "article-a", "score": 0.7},
            {"unit_id": "a-window-2", "source_entity_id": "article-a", "score": 0.9},
            {"unit_id": "b-window-1", "source_entity_id": "article-b", "score": 0.8},
        ]
    )
    dense = [
        {
            "channel": "dense",
            "rank": rank,
            "unit_id": hit["best_window_unit_id"],
            "source_entity_id": hit["source_entity_id"],
            "score": hit["score"],
        }
        for rank, hit in enumerate(collapsed, start=1)
    ]

    results = weighted_rrf([], dense, [])

    assert [hit["source_entity_id"] for hit in results] == ["article-a", "article-b"]
    assert [hit["score"] for hit in results] == pytest.approx([2 / 61, 2 / 62])


@pytest.mark.parametrize(
    ("hits", "message"),
    [
        ([_hit("dense", 2, "a")], "rank"),
        ([_hit("dense", 1, "a"), _hit("dense", 2, "a")], "duplicate"),
        ([_hit("bm25", 1, "a")], "channel"),
        ([{**_hit("dense", 1, "a"), "source_entity_id": ""}], "source_entity_id"),
    ],
)
def test_weighted_rrf_rejects_malformed_channel_hits(hits, message):
    with pytest.raises(ValueError, match=message):
        weighted_rrf([], hits, [])


@pytest.mark.parametrize(
    "weights",
    [
        (0, 0, 0),
        (-1, 2, 1),
        (float("inf"), 2, 1),
        (float("nan"), 2, 1),
        (1, 2),
        (True, 2, 1),
    ],
)
def test_weighted_rrf_rejects_invalid_weights(weights):
    with pytest.raises((TypeError, ValueError), match="weight"):
        weighted_rrf([], [], [], weights=weights)


def test_weighted_rrf_limits_input_and_output_to_100():
    hits = [_hit("dense", rank, f"unit-{rank}") for rank in range(1, 102)]

    with pytest.raises(ValueError, match="100"):
        weighted_rrf([], hits, [])

    results = weighted_rrf([], hits[:100], [], limit=7)
    assert len(results) == 7
    assert results[0]["source_entity_id"] == "unit-1"

    with pytest.raises(ValueError, match="limit"):
        weighted_rrf([], [], [], limit=101)


def test_full_fusion_keeps_channel_union_and_preserves_existing_top100():
    channels = [
        [_hit(channel, i + 1, f"{channel}-{i}") for i in range(100)]
        for channel in ("exact_reference", "dense", "bm25")
    ]
    full = rank_fusion_candidates(*channels)
    assert len(full) == 300
    assert weighted_rrf(*channels) == full[:100]
