import pytest

from labor_law_rag import retrieval


def test_b0_window_scores_collapse_to_article_max_before_rrf():
    collapse = getattr(retrieval, "collapse_b0_window_hits", None)
    assert callable(collapse)

    bm25 = collapse(
        [
            {"unit_id": "article-1-window-0", "source_entity_id": "article-1", "score": 0.4},
            {"unit_id": "article-1-window-1", "source_entity_id": "article-1", "score": 0.8},
            {"unit_id": "article-2-window-0", "source_entity_id": "article-2", "score": 0.8},
        ]
    )
    dense = collapse(
        [
            {"unit_id": "article-1-window-0", "source_entity_id": "article-1", "score": 0.95},
            {"unit_id": "article-1-window-1", "source_entity_id": "article-1", "score": 0.2},
            {"unit_id": "article-2-window-0", "source_entity_id": "article-2", "score": 0.3},
        ]
    )

    assert bm25 == [
        {
            "source_entity_id": "article-1",
            "score": 0.8,
            "best_window_unit_id": "article-1-window-1",
        },
        {
            "source_entity_id": "article-2",
            "score": 0.8,
            "best_window_unit_id": "article-2-window-0",
        },
    ]
    assert isinstance(dense, list)
    assert dense[0] == {
        "source_entity_id": "article-1",
        "score": 0.95,
        "best_window_unit_id": "article-1-window-0",
    }


def test_b0_window_score_collapse_rejects_invalid_identity_or_score():
    collapse = getattr(retrieval, "collapse_b0_window_hits", None)
    assert callable(collapse)

    with pytest.raises(ValueError, match="unit_id"):
        collapse([{"source_entity_id": "article-1", "score": 0.5}])
    with pytest.raises(ValueError, match="finite"):
        collapse([{"unit_id": "window-1", "source_entity_id": "article-1", "score": float("nan")}])
