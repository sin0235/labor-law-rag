"""Scope seed không đồng nhất unit context với điều kiện pháp lý được phép dùng."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from labor_law_rag.retrieval import c1_content, c1_units


def _row(row_id, path, *, artifact="a", content="b" * 64, unit_type="PROVISION_VERSION"):
    return {
        "row_id": row_id,
        "unit_id": f"u{row_id}",
        "source_entity_id": f"v{row_id}",
        "unit_type": unit_type,
        "document": {"number": "45/2013/NĐ-CP"},
        "structure": {"path": path},
        "provenance": {"artifact_id": artifact, "source_content_hash": content},
    }


def _plan(path=None, number="45/2013/NĐ-CP"):
    return {
        "explicit_document_refs": [],
        "unresolved_fields": [],
        "explicit_provision_refs": []
        if path is None
        else [{"path": path, "document_number": number}],
    }


def test_scope_separates_article_context_and_structural_nodes_from_provisions():
    rows = [
        _row(0, ["CHAPTER:I"]),
        _row(1, ["CHAPTER:I", "ARTICLE:1"]),
        _row(2, ["CHAPTER:I", "ARTICLE:1", "CLAUSE:1"]),
        _row(3, ["CHAPTER:I", "ARTICLE:1", "CLAUSE:1", "POINT:a"]),
        _row(4, ["CHAPTER:I", "ARTICLE:2"]),
        _row(5, [], unit_type="LEGISLATIVE_ACTION"),
    ]
    before = deepcopy(rows)
    result = c1_units.provision_retrieval_scope(_plan(), rows, set(range(6)))
    assert result["row_ids"] == {2, 3, 4, 5}
    assert result["context_only_reason_counts"] == {
        "STRUCTURAL_CONTEXT": 1,
        "ARTICLE_PARENT_CONTEXT": 1,
    }
    assert rows == before


@pytest.mark.parametrize(
    ("artifact", "content", "child_allowed"),
    [
        ("other", "b" * 64, True),
        ("a", "c" * 64, True),
        ("a", "b" * 64, False),
    ],
)
def test_scope_does_not_merge_other_sources_or_unavailable_children(
    artifact, content, child_allowed
):
    rows = [
        _row(0, ["ARTICLE:1"]),
        _row(1, ["ARTICLE:1", "CLAUSE:1"], artifact=artifact, content=content),
    ]
    allowed = {0, 1} if child_allowed else {0}
    result = c1_units.provision_retrieval_scope(_plan(), rows, allowed)
    assert result["row_ids"] == allowed


def test_scope_keeps_whole_article_when_the_query_requests_that_target():
    rows = [_row(0, ["CHAPTER:I", "ARTICLE:1"]), _row(1, ["CHAPTER:I", "ARTICLE:1", "CLAUSE:1"])]
    result = c1_units.provision_retrieval_scope(_plan(["ARTICLE:1"]), rows, {0, 1})
    assert result["row_ids"] == {0, 1}
    assert result["preserved_reference_row_ids"] == [0]
    other = c1_units.provision_retrieval_scope(_plan(["ARTICLE:1"], "99/2020/QH14"), rows, {0, 1})
    assert other["row_ids"] == {1}


def test_requesting_a_clause_does_not_promote_its_entire_article():
    rows = [_row(0, ["ARTICLE:1"]), _row(1, ["ARTICLE:1", "CLAUSE:1"])]
    result = c1_units.provision_retrieval_scope(_plan(["ARTICLE:1", "CLAUSE:1"]), rows, {0, 1})
    assert result["row_ids"] == {1}
    assert result["preserved_reference_row_ids"] == []


@pytest.mark.parametrize("direct_article", [False, True])
def test_content_applies_unit_scope_before_scoring_and_preserves_source_units(
    monkeypatch, direct_article
):
    rows = [
        _row(0, ["CHAPTER:I"]),
        _row(1, ["CHAPTER:I", "ARTICLE:1"]),
        _row(2, ["CHAPTER:I", "ARTICLE:1", "CLAUSE:1"]),
        _row(3, ["ARTICLE:2"]),
    ]
    units = {
        row["source_entity_id"]: {
            "unit_id": row["unit_id"],
            "source_entity_id": row["source_entity_id"],
            "unit_type": "PROVISION_VERSION",
            "text_raw": f"Nội dung nguồn {row['row_id']}.",
            "retrieval_text": "[DOCUMENT] 45/2013/NĐ-CP — Nguồn\n[STRUCTURE] "
            + " > ".join(row["structure"]["path"])
            + f"\n[TEXT] Nội dung nguồn {row['row_id']}.",
            "provenance": row["provenance"],
        }
        for row in rows
    }
    before = deepcopy(units)
    unit_allowed = {1, 2, 3} if direct_article else {2, 3}
    allowed = {1, 2} if direct_article else {1, 2, 3}
    calls = []

    def score(question, *, eligible_row_ids):
        calls.append(eligible_row_ids)
        assert eligible_row_ids == allowed
        return {i: 1 / (i + 1) for i in eligible_row_ids}

    def rerank(question, windows):
        return [{**row, "reranker_score": 1.0} for row in windows]

    retriever = SimpleNamespace(metadata=rows, score_rows=score)
    engine = SimpleNamespace(
        units=list(units.values()),
        dense=retriever,
        bm25=retriever,
        metadata_dir=None,
        metadata_by_row_id={row["row_id"]: row for row in rows},
        metadata_by_unit_id={row["unit_id"]: row for row in rows},
        row_by_entity={row["source_entity_id"]: row["row_id"] for row in rows},
        document_aliases={},
        graph_config={},
        graph_binding={},
        index_input_hashes={},
        snapshot_cutoff="2026-09-04",
        reranker_max_length=1024,
        reranker_batch_size=4,
        _load_content_graph=lambda: SimpleNamespace(nodes={}, edges={}, outgoing={}),
        reranker=SimpleNamespace(
            rerank=rerank,
            model_info={
                "name": "BAAI/bge-reranker-v2-m3",
                "revision": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
                "max_length": 1024,
                "batch_size": 4,
            },
        ),
    )
    plan = _plan(["ARTICLE:1"] if direct_article else None)
    plan.update(question="Hỏi nội dung nguồn", issues=[])
    monkeypatch.setattr(c1_content, "compile_query", lambda *args, **kwargs: plan)
    monkeypatch.setattr(c1_content, "_content_units", lambda _: units)
    monkeypatch.setattr(c1_content, "retrieve_exact_reference_seeds", lambda *args, **kwargs: [])
    result = c1_content.retrieve_content(engine, "Hỏi nội dung nguồn")
    assert calls == [allowed, allowed]
    assert {r["row_id"] for r in result["reranked_candidates"]} == (
        {1, 2} if direct_article else allowed
    )
    assert result["candidate_scope"]["rankable_rows"] == len(unit_allowed)
    assert result["candidate_scope"]["source_locator_rows"] == len(allowed)
    assert result["eligibility"] is None and result["normative_answer_verified"] is False
    assert units == before
