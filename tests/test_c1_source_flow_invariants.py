"""Relevance seed và điều kiện nguồn không được đổi khi qua adapter C1."""

from types import SimpleNamespace

from labor_law_rag.retrieval.c1_content import canonical_content_windows
from labor_law_rag.retrieval.c1_snapshot import expand_snapshot_candidates


def test_no_graph_or_locator_constraint_keeps_the_fused_seed_ranking():
    units, metadata = {}, {}
    fused = [
        {"source_entity_id": sid, "rank": i + 1, "score": 0.04 - i * 0.001}
        for i, sid in enumerate(("strong", "second", "third"))
    ]
    complete = [
        {"source_entity_id": sid, "rank": i + 1, "score": 0.05 - i * 0.001}
        for i, sid in enumerate(("third", "second", "strong"))
    ]
    for sid in ("strong", "second", "third"):
        uid = "unit-" + sid
        units[sid] = {"unit_id": uid, "source_entity_id": sid, "unit_type": "PROVISION_VERSION"}
        metadata[uid] = {
            "unit_id": uid,
            "source_entity_id": sid,
            "document": {"number": "01/TEST"},
            "structure": {"path": ["ARTICLE:" + sid]},
        }
    engine = SimpleNamespace(graph_config={}, metadata_by_unit_id=metadata)
    plan = {
        "question": "Đọc nội dung",
        "issues": [
            {
                "issue_id": "I1",
                "text": "Đọc nội dung",
                "case_fact_ids": [],
                "explicit_document_refs": [],
                "explicit_provision_refs": [],
            }
        ],
    }
    graph = SimpleNamespace(nodes={}, edges={}, outgoing={})
    ids, expansion = expand_snapshot_candidates(
        engine, graph, units, plan, fused, complete, {sid: (sid,) for sid in units}
    )
    assert expansion["paths"] == []
    assert ids == [row["source_entity_id"] for row in fused]


def test_article_frame_keeps_source_bound_conditions_outside_its_body():
    condition = "Chỉ áp dụng cho người lao động làm việc ở nước ngoài."
    body = "Người lao động được hưởng quyền lợi sau."
    metadata = {
        "u": {
            "source_entity_id": "v",
            "structure": {"path": ["CHAPTER:1", "ARTICLE:2"]},
            "provenance": {"artifact_id": "source"},
        }
    }
    window = {
        "unit_id": "u",
        "source_entity_id": "v",
        "text": "[DOCUMENT] D\n[STRUCTURE] CHAPTER:1 > ARTICLE:2\n[STRUCTURAL_CONTEXT]\n"
        + condition
        + "\n[TEXT] "
        + body,
    }
    frames = canonical_content_windows(window, ["u"], metadata)
    assert condition in " ".join(frame["text"] for frame in frames)
    assert body in " ".join(frame["text"] for frame in frames)


def test_locator_ambiguity_does_not_delete_proved_source_candidates():
    units = {
        "source": {"unit_id": "u", "source_entity_id": "source", "unit_type": "PROVISION_VERSION"}
    }
    metadata = {
        "u": {
            "unit_id": "u",
            "source_entity_id": "source",
            "document": {"number": "01/TEST"},
            "structure": {"path": ["ARTICLE:1"]},
        }
    }
    fused = [{"source_entity_id": "source", "rank": 1, "score": 0.04}]
    plan = {
        "question": "Đọc văn bản đang mơ hồ",
        "issues": [
            {
                "issue_id": "I1",
                "text": "Đọc nguồn",
                "case_fact_ids": [],
                "explicit_document_refs": [],
                "explicit_provision_refs": [],
            }
        ],
        "unresolved_fields": [
            {"issue_id": "I1", "reason": "AMBIGUOUS_DOCUMENT_ALIAS", "field": "document_number"}
        ],
    }
    graph = SimpleNamespace(nodes={}, edges={}, outgoing={})
    engine = SimpleNamespace(graph_config={}, metadata_by_unit_id=metadata)
    ids, expansion = expand_snapshot_candidates(
        engine, graph, units, plan, fused, fused, {"source": ("source",)}
    )
    assert ids == ["source"]
    assert expansion["issue_blockers"] == [
        {"issue_id": "I1", "reason_code": "AMBIGUOUS_DOCUMENT_ALIAS"}
    ]


def test_resolved_document_scope_is_applied_before_channel_cutoff(monkeypatch):
    from labor_law_rag.retrieval import c1_content

    rows, units, calls = [], {}, []
    for i in range(102):
        sid, uid = f"v{i}", f"u{i}"
        number = "01/TEST" if i == 0 else "02/TEST"
        rows.append(
            {
                "row_id": i,
                "unit_id": uid,
                "source_entity_id": sid,
                "unit_type": "PROVISION_VERSION",
                "document": {"number": number},
                "structure": {"path": [f"ARTICLE:{i + 1}"]},
                "provenance": {"artifact_id": sid, "source_content_hash": "b" * 64},
            }
        )
        units[sid] = {
            **rows[-1],
            "text_raw": f"Nguồn {i}",
            "retrieval_text": f"[DOCUMENT] {number}\n[STRUCTURE] ARTICLE:{i + 1}\n[TEXT] Nguồn {i}",
        }

    def score(_question, *, eligible_row_ids):
        calls.append(eligible_row_ids)
        return {i: 0.0001 if i == 0 else 1.0 for i in eligible_row_ids}

    retriever = SimpleNamespace(metadata=rows, score_rows=score)
    engine = SimpleNamespace(
        units=list(units.values()),
        dense=retriever,
        bm25=retriever,
        metadata_dir=None,
        metadata_by_row_id={r["row_id"]: r for r in rows},
        metadata_by_unit_id={r["unit_id"]: r for r in rows},
        row_by_entity={r["source_entity_id"]: r["row_id"] for r in rows},
        document_aliases={},
        graph_config={},
        graph_binding={},
        index_input_hashes={},
        snapshot_cutoff="2026-09-04",
        reranker_max_length=1024,
        reranker_batch_size=4,
        _load_content_graph=lambda: SimpleNamespace(nodes={}, edges={}, outgoing={}),
        reranker=SimpleNamespace(
            rerank=lambda q, passages: [{**r, "reranker_score": 1.0} for r in passages],
            model_info={
                "name": "BAAI/bge-reranker-v2-m3",
                "revision": "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
                "max_length": 1024,
                "batch_size": 4,
            },
        ),
    )
    plan = {
        "question": "Đọc văn bản nguồn đã chỉ rõ",
        "issues": [
            {
                "issue_id": "I1",
                "text": "Đọc nguồn",
                "explicit_document_refs": [{"number": "01/TEST"}],
                "explicit_provision_refs": [],
                "case_fact_ids": [],
            }
        ],
    }
    plan.update(
        explicit_document_refs=[{"number": "01/TEST"}],
        explicit_provision_refs=[],
        unresolved_fields=[],
    )
    monkeypatch.setattr(c1_content, "compile_query", lambda *args, **kwargs: plan)
    monkeypatch.setattr(c1_content, "_content_units", lambda _: units)
    monkeypatch.setattr(c1_content, "retrieve_exact_reference_seeds", lambda *args, **kwargs: [])
    result = c1_content.retrieve_content(engine, plan["question"])
    assert [r["unit_id"] for r in result["reranked_candidates"]] == ["u0"]
    assert calls == [{0}, {0}]


def test_source_locator_masks_union_issues_without_promoting_unavailable_rows():
    from labor_law_rag.retrieval.c1_snapshot import source_retrieval_rows

    rows = [
        {"row_id": i, "document": {"number": number}, "structure": {"path": ["ARTICLE:1"]}}
        for i, number in enumerate(("01/TEST", "02/TEST", "03/TEST", "01/TEST"))
    ]
    plan = {
        "question": "Đọc hai văn bản",
        "issues": [
            {"issue_id": "I1", "explicit_document_refs": [{"number": "01/TEST"}]},
            {"issue_id": "I2", "explicit_document_refs": [{"number": "02/TEST"}]},
        ],
    }
    assert source_retrieval_rows(plan, rows, {0, 1, 2}) == {0, 1}
    plan["unresolved_fields"] = [{"issue_id": "I1", "reason": "AMBIGUOUS_DOCUMENT_ALIAS"}]
    assert source_retrieval_rows(plan, rows, {0, 1, 2}) == {0, 1, 2}


def test_channel_cutoff_does_not_promote_weak_hits_without_ownership_proof(monkeypatch):
    from labor_law_rag.retrieval import c1_content

    metadata = [
        {
            "row_id": i,
            "unit_id": f"u{i}",
            "source_entity_id": f"v{i}",
            "structure": {
                "path": ["ARTICLE:1", f"CLAUSE:{i + 1}"] if i < 100 else [f"ARTICLE:{i - 98}"]
            },
            "provenance": {"artifact_id": "source-a"},
        }
        for i in range(102)
    ]
    scores = {i: 1 / (i + 1) for i in range(102)}
    retriever = SimpleNamespace(metadata=metadata, score_rows=lambda *args, **kwargs: scores)
    engine = SimpleNamespace(
        metadata_dir=None,
        metadata_by_row_id={r["row_id"]: r for r in metadata},
        dense=retriever,
        bm25=retriever,
    )
    monkeypatch.setattr(c1_content, "retrieve_exact_reference_seeds", lambda *args, **kwargs: [])
    channels, complete = c1_content._retrieve_channels(
        engine,
        "Đọc các phạm vi nguồn",
        {},
        set(scores),
        {row["source_entity_id"]: row["source_entity_id"] for row in metadata},
    )
    for name in ("dense", "bm25"):
        hits = channels[name]
        assert len(hits) == len({r["source_entity_id"] for r in hits}) == 100
        assert [r["source_entity_id"] for r in hits[:3]] == ["v0", "v1", "v2"]
        assert not {"v100", "v101"} & {r["source_entity_id"] for r in hits}
        assert [r["rank"] for r in hits] == list(range(1, 101))
        assert all(r["score"] == scores[r["row_id"]] for r in hits)
    assert len(complete) == 102
