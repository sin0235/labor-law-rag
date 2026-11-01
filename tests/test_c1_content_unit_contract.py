"""Điểm relevance phải thuộc đúng unit, không mượn sibling qua Điều đại diện."""

from types import SimpleNamespace

import pytest

from labor_law_rag.retrieval import c1_content
from labor_law_rag.retrieval._ranking import weighted_rrf


def test_channels_keep_distinct_provisions_within_the_same_article(monkeypatch):
    metadata = [
        {"row_id": i, "unit_id": sid, "source_entity_id": sid}
        for i, sid in enumerate(("clause-1", "clause-2", "other-article"))
    ]
    engine = SimpleNamespace(
        metadata_dir=None,
        metadata_by_row_id={r["row_id"]: r for r in metadata},
        dense=SimpleNamespace(
            metadata=metadata, score_rows=lambda *args, **kwargs: {0: 0.9, 1: 0.1, 2: 0.8}
        ),
        bm25=SimpleNamespace(
            metadata=metadata, score_rows=lambda *args, **kwargs: {0: 0.1, 1: 10.0, 2: 9.0}
        ),
    )
    monkeypatch.setattr(c1_content, "retrieve_exact_reference_seeds", lambda *args, **kwargs: [])
    channels, complete = c1_content._retrieve_channels(
        engine,
        "Hỏi",
        {},
        {0, 1, 2},
        {row["source_entity_id"]: row["source_entity_id"] for row in metadata},
    )
    fused = weighted_rrf(*(channels[name] for name in ("exact_reference", "dense", "bm25")))
    assert len(fused) == 3
    scores = {r["source_entity_id"]: r["score"] for r in fused}
    assert scores["clause-1"] == pytest.approx(2 / 61 + 1 / 63)
    assert scores["clause-2"] == pytest.approx(2 / 63 + 1 / 61)
    assert {r["source_entity_id"]: r["score"] for r in complete} == scores
    assert all(
        hit is None or hit["source_entity_id"] == row["source_entity_id"]
        for row in fused
        for hit in row["channel_hits"].values()
    )


def test_reranker_cannot_borrow_a_siblings_body_from_its_article(monkeypatch):
    lead = "Người lao động thuộc trường hợp sau:"
    child_text = "Có đủ sáu tháng đóng bảo hiểm."
    sibling = "SIBLING: Trách nhiệm của người sử dụng lao động."
    parent = {
        "unit_id": "article",
        "source_entity_id": "va",
        "text_raw": lead + child_text + sibling,
        "retrieval_text": "[DOCUMENT] D\n[TEXT] " + lead + child_text + sibling,
        "provenance": {"artifact_id": "a"},
    }
    child = {
        "unit_id": "clause",
        "source_entity_id": "vc",
        "text_raw": child_text,
        "retrieval_text": "[DOCUMENT] D\n[STRUCTURAL_CONTEXT]\n" + lead + "\n[TEXT] " + child_text,
        "structural_context_sources": [{"kind": "DIRECT_CONTENT", "text": lead}],
        "provenance": {"artifact_id": "a"},
    }
    monkeypatch.setattr(c1_content, "content_unit_chain", lambda *args: [parent, child])
    windows, contexts, sources = c1_content.content_reranker_windows(
        SimpleNamespace(nodes={}),
        {"va": parent, "vc": child},
        ["vc"],
    )
    metadata = {
        u["unit_id"]: {**u, "structure": {"path": path}}
        for u, path in ((parent, ["ARTICLE:1"]), (child, ["ARTICLE:1", "CLAUSE:1"]))
    }
    frames = c1_content.canonical_content_windows(windows[0], contexts["clause"], metadata)
    assert contexts == {"clause": ["clause"]}
    assert [row["source_entity_id"] for row in sources["clause"]] == ["vc"]
    assert lead in frames[0]["text"] and child_text in frames[0]["text"]
    assert all(sibling not in row["text"] for row in frames)
    assert all(row["provider_unit_ids"] == ["clause"] for row in frames)
