"""Tín hiệu Khoản/Điểm chỉ hội tụ vào Điều sở hữu thật có proof cùng nguồn."""

from types import SimpleNamespace
from typing import Any, cast

import pytest

from labor_law_rag.retrieval import c1_content


def source_fixture():
    units = {}
    metadata = []
    for i, (sid, path, raw) in enumerate(
        (
            ("article", ["ARTICLE:1"], "Nội dung A. Nội dung B."),
            ("a", ["ARTICLE:1", "CLAUSE:1"], "Nội dung A."),
            ("b", ["ARTICLE:1", "CLAUSE:2"], "Nội dung B."),
            ("other", ["ARTICLE:2"], "Nội dung khác."),
        )
    ):
        units[sid] = {
            "unit_id": sid,
            "source_entity_id": sid,
            "text_raw": raw,
            "retrieval_text": "[DOCUMENT] 01/TEST\n[STRUCTURE] "
            + " > ".join(path)
            + "\n[TEXT] "
            + raw,
            "structural_context_sources": [],
            "unit_type": "PROVISION_VERSION",
            "provenance": {"artifact_id": "source", "source_content_hash": "b" * 64},
        }
        metadata.append(
            {
                "row_id": i,
                "unit_id": sid,
                "source_entity_id": sid,
                "unit_type": "PROVISION_VERSION",
                "document": {"number": "01/TEST"},
                "structure": {"path": path},
                "provenance": units[sid]["provenance"],
            }
        )
    engine = SimpleNamespace(
        metadata_dir=None,
        metadata_by_row_id={row["row_id"]: row for row in metadata},
        metadata_by_unit_id={row["unit_id"]: row for row in metadata},
    )
    graph = SimpleNamespace(nodes={})
    return engine, graph, units, metadata


def test_channels_join_child_signals_on_actual_owner_and_keep_the_raw_graph_tail(monkeypatch):
    engine, _graph, _units, metadata = source_fixture()
    engine.dense = SimpleNamespace(
        metadata=metadata, score_rows=lambda *args, **kwargs: {1: 0.9, 2: 0.1, 3: 0.8}
    )
    engine.bm25 = SimpleNamespace(
        metadata=metadata, score_rows=lambda *args, **kwargs: {1: 0.1, 2: 10.0, 3: 9.0}
    )
    monkeypatch.setattr(c1_content, "retrieve_exact_reference_seeds", lambda *args, **kwargs: [])
    owners = {"a": "article", "b": "article", "other": "other"}
    channels, complete = c1_content._retrieve_channels(engine, "Đọc nguồn", {}, {1, 2, 3}, owners)
    # Giữ nguyên lời gọi thuộc tính cho các test xfail sau rollback C1 v48.
    fused = cast(Any, c1_content).weighted_rrf(
        *(channels[name] for name in ("exact_reference", "dense", "bm25"))
    )
    assert [row["source_entity_id"] for row in fused] == ["article", "other"]
    assert fused[0]["score"] == pytest.approx(3 / 61)
    assert channels["dense"][0]["channel_signal_source_entity_id"] == "a"
    assert channels["bm25"][0]["channel_signal_source_entity_id"] == "b"
    assert all(
        hit["unit_id"] == hit["source_entity_id"] == "article"
        for hit in (channels["dense"][0], channels["bm25"][0])
    )
    assert {row["source_entity_id"] for row in complete} == {"a", "b", "other"}
    from labor_law_rag.retrieval.c1_snapshot import expand_snapshot_candidates

    engine.graph_config = {}
    plan = {
        "question": "Đọc nguồn",
        "issues": [
            {
                "issue_id": "I1",
                "text": "Đọc nguồn",
                "case_fact_ids": [],
                "explicit_document_refs": [],
                "explicit_provision_refs": [],
            }
        ],
    }
    graph = SimpleNamespace(nodes={}, edges={}, outgoing={})
    ids, expansion = expand_snapshot_candidates(
        engine, graph, _units, plan, fused, complete, {sid: (sid,) for sid in _units}
    )
    assert ids == ["article", "other"] and expansion["paths"] == []


def test_only_proved_containing_owner_within_the_resolved_locator_can_be_used(monkeypatch):
    engine, graph, units, _metadata = source_fixture()
    monkeypatch.setattr(
        c1_content,
        "content_unit_chain",
        lambda g, u, sid, v: [u["article"], u[sid]] if sid in {"a", "b"} else [u[sid]],
    )
    assert cast(Any, c1_content).source_owner_projection(engine, graph, units, {0, 1, 2, 3}) == {
        "article": "article",
        "a": "article",
        "b": "article",
        "other": "other",
    }
    # Hỏi đích Khoản cụ thể không được thay bằng Điều nằm ngoài locator.
    assert cast(Any, c1_content).source_owner_projection(engine, graph, units, {1}) == {"a": "a"}


@pytest.mark.parametrize(
    "parent_path,child_path",
    [
        (["APPENDIX:A", "FORM:08"], ["APPENDIX:A", "FORM:08", "FORM_FIELD:1"]),
        (["SECTION:I", "CLAUSE:1"], ["SECTION:I", "CLAUSE:1", "POINT:a"]),
        (["ARTICLE:8"], ["ARTICLE:8", "ARTICLE:1"]),
    ],
)
def test_source_owner_matches_the_existing_physical_source_groups(
    monkeypatch, parent_path, child_path
):
    engine, graph, units, _metadata = source_fixture()
    units = {sid: units[sid] for sid in ("article", "a")}
    units["article"]["text_raw"] = "Lời dẫn chung. Nội dung A. Nội dung B."
    for sid, path in (("article", parent_path), ("a", child_path)):
        engine.metadata_by_unit_id[sid]["structure"]["path"] = path
        units[sid]["retrieval_text"] = (
            "[DOCUMENT] 01/TEST\n[STRUCTURE] "
            + " > ".join(path)
            + "\n[TEXT] "
            + units[sid]["text_raw"]
        )
    monkeypatch.setattr(
        c1_content,
        "content_unit_chain",
        lambda g, u, sid, v: [u["article"], u[sid]] if sid == "a" else [u[sid]],
    )
    owners = cast(Any, c1_content).source_owner_projection(engine, graph, units, {0, 1})
    assert owners == {"article": "article", "a": "article"}
    assert cast(Any, c1_content).source_owner_projection(engine, graph, units, {1}) == {"a": "a"}
    windows, contexts, _sources = c1_content.content_reranker_windows(graph, units, [owners["a"]])
    frames = c1_content.canonical_content_windows(
        windows[0], contexts["article"], engine.metadata_by_unit_id
    )
    assert all(frame["provider_unit_ids"] == ["article"] for frame in frames)
    assert "Lời dẫn chung." in frames[0]["text"]


def test_form_fields_cannot_borrow_a_different_forms_source_owner(monkeypatch):
    engine, graph, units, _metadata = source_fixture()
    units = {sid: units[sid] for sid in ("article", "a")}
    engine.metadata_by_unit_id["article"]["structure"]["path"] = ["APPENDIX:A", "FORM:08"]
    engine.metadata_by_unit_id["a"]["structure"]["path"] = ["APPENDIX:A", "FORM:09", "FORM_FIELD:1"]
    monkeypatch.setattr(
        c1_content,
        "content_unit_chain",
        lambda g, u, sid, v: [u["article"], u[sid]] if sid == "a" else [u[sid]],
    )
    assert cast(Any, c1_content).source_owner_projection(engine, graph, units, {0, 1})["a"] == "a"


def test_selected_article_is_scored_under_its_own_text_and_id():
    engine, graph, units, _metadata = source_fixture()
    windows, contexts, _sources = c1_content.content_reranker_windows(graph, units, ["article"])
    frames = {
        row["unit_id"]: c1_content.canonical_content_windows(
            row, contexts[row["unit_id"]], engine.metadata_by_unit_id
        )
        for row in windows
    }
    seen = []

    def score(_question, inputs):
        seen.extend(inputs)
        return [{**row, "reranker_score": 0.8} for row in inputs]

    result = c1_content.rerank_content_windows(
        SimpleNamespace(rerank=score), "Đọc nguồn", windows, units, frames
    )
    assert len(result) == 1 and result[0]["source_entity_id"] == result[0]["unit_id"] == "article"
    assert result[0]["text"] == units["article"]["retrieval_text"]
    assert all(
        row["source_entity_id"] == "article" and units["article"]["text_raw"] in row["text"]
        for row in seen
    )
    assert result[0]["reranker_context_window_scores"][0]["provider_unit_ids"] == ["article"]
    assert contexts == {"article": ["article"]}


def test_source_search_keeps_the_articles_own_signal_without_relaxing_normative_scope(monkeypatch):
    from labor_law_rag.retrieval.c1_units import provision_retrieval_scope

    engine, _graph, units, metadata = source_fixture()
    graph = SimpleNamespace(nodes={}, edges={}, outgoing={})
    calls = []

    def scores(_question, *, eligible_row_ids):
        calls.append(eligible_row_ids)
        return {i: 1.0 if i == 0 else 0.1 for i in eligible_row_ids}

    retriever = SimpleNamespace(metadata=metadata, score_rows=scores)
    engine.dense = engine.bm25 = retriever
    engine.units = list(units.values())
    engine.row_by_entity = {row["source_entity_id"]: row["row_id"] for row in metadata}
    engine.document_aliases, engine.graph_config = {}, {}
    engine.graph_binding, engine.index_input_hashes = {}, {}
    engine.snapshot_cutoff, engine.reranker_max_length, engine.reranker_batch_size = (
        "2026-09-04",
        1024,
        4,
    )
    engine._load_content_graph = lambda: graph
    engine.reranker = SimpleNamespace(
        rerank=lambda q, windows: [{**row, "reranker_score": 0.7} for row in windows],
        model_info={
            "name": "BAAI/bge-reranker-v2-m3",
            "revision": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
            "max_length": 1024,
            "batch_size": 4,
        },
    )
    plan = {
        "question": "Đọc nguồn",
        "issues": [
            {
                "issue_id": "I1",
                "text": "Đọc nguồn",
                "case_fact_ids": [],
                "explicit_document_refs": [],
                "explicit_provision_refs": [],
            }
        ],
        "explicit_document_refs": [],
        "explicit_provision_refs": [],
        "unresolved_fields": [],
    }
    assert 0 not in provision_retrieval_scope(plan, metadata, set(range(4)))["row_ids"]
    monkeypatch.setattr(c1_content, "compile_query", lambda *args, **kwargs: plan)
    monkeypatch.setattr(c1_content, "_content_units", lambda _: units)
    monkeypatch.setattr(
        c1_content,
        "content_unit_chain",
        lambda g, u, sid, v: [u["article"], u[sid]] if sid in {"a", "b"} else [u[sid]],
    )
    monkeypatch.setattr(c1_content, "retrieve_exact_reference_seeds", lambda *args, **kwargs: [])
    result = c1_content.retrieve_content(engine, plan["question"])
    assert calls == [set(range(4)), set(range(4))]
    assert result["channels"]["dense"][0]["channel_signal_source_entity_id"] == "article"
    assert result["candidate_scope"]["source_owner_projection"]["parent_signal_rows_added"] == 1
    assert 0 not in provision_retrieval_scope(plan, metadata, set(range(4)))["row_ids"]


@pytest.mark.parametrize("broken", ["body", "artifact", "unproved"])
def test_missing_source_ownership_proof_never_lends_the_parent_signal(monkeypatch, broken):
    engine, graph, units, _metadata = source_fixture()
    if broken == "body":
        units["article"]["text_raw"] = "Không chứa Khoản đang tìm."
    if broken == "artifact":
        units["article"]["provenance"] = {"artifact_id": "other-source"}
    monkeypatch.setattr(
        c1_content,
        "content_unit_chain",
        lambda g, u, sid, v: (
            [u["article"], u[sid]] if sid == "a" and broken != "unproved" else [u[sid]]
        ),
    )
    assert cast(Any, c1_content).source_owner_projection(engine, graph, units, {0, 1})["a"] == "a"
