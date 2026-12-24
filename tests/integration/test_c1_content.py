"""Nhánh nội dung không được làm biến đổi gate hoặc dữ liệu normative."""

import copy
from types import SimpleNamespace
from typing import Any, cast

import pytest

from labor_law_rag.retrieval import C1Pipeline, c1_content
from tests.integration.test_c1_pipeline import _indexed_c1, _TrackingReranker


def test_content_reads_source_without_date_but_normative_still_clarifies(tmp_path, monkeypatch):
    index, _, _, _, _ = _indexed_c1(tmp_path, monkeypatch)
    engine = C1Pipeline(index)
    before = copy.deepcopy(engine.units)
    graph = SimpleNamespace(nodes={}, edges={}, outgoing={})
    monkeypatch.setattr(engine, "_load_content_graph", lambda: graph)
    engine.graph_config = {}
    monkeypatch.setattr(engine, "reranker", _TrackingReranker())
    result = c1_content.retrieve_content(engine, "cobalt hợp đồng lao động là gì?")
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["reranked_candidates"]
    assert result["task_mode"] == "SNAPSHOT_QA"
    assert result["normative_answer_verified"] is False
    assert result["eligibility"] is None
    assert result["query_plan"]["legal_as_of"] is None
    assert result["query_plan"]["unresolved_fields"]
    assert engine.units == before
    assert engine.retrieve("cobalt hợp đồng lao động là gì?")["status"] == "NEED_TIME_CLARIFICATION"


def test_content_does_not_admit_unverified_candidate_text(tmp_path, monkeypatch):
    index, _, _, _, _ = _indexed_c1(tmp_path, monkeypatch)
    engine = C1Pipeline(index)
    for unit in engine.units:
        if unit["unit_type"] == "PROVISION_VERSION":
            unit["verification_status"] = "CANDIDATE_TRANSITION_UNRESOLVED"
            unit.pop("source_content_verification", None)
    with pytest.raises(ValueError, match="proof nguồn"):
        c1_content.retrieve_content(engine, "cobalt là gì?")


@pytest.mark.parametrize("tamper", ["text", "unit_id", "source_entity_id", "reranker_score"])
def test_content_rejects_corrupted_reranker_result(tmp_path, monkeypatch, tamper):
    index, _, _, _, _ = _indexed_c1(tmp_path, monkeypatch)
    engine = C1Pipeline(index)
    monkeypatch.setattr(
        engine, "_load_content_graph", lambda: SimpleNamespace(nodes={}, edges={}, outgoing={})
    )
    engine.graph_config = {}

    class Corrupt(_TrackingReranker):
        def rerank(self, question, windows, *, source_budget=100):
            result = super().rerank(question, windows, source_budget=source_budget)
            result[0][tamper] = float("nan") if tamper == "reranker_score" else "changed"
            return result

    monkeypatch.setattr(engine, "reranker", Corrupt())
    with pytest.raises(ValueError, match="mapping/text"):
        c1_content.retrieve_content(engine, "cobalt là gì?")


def test_content_reference_expansion_requires_proof_and_obeys_pool_budget(monkeypatch):
    seeds = [f"v{i}" for i in range(100)]
    units = dict.fromkeys([*seeds, "referenced", "unproved"])
    edges = {
        "good": {
            "edge_type": "REFERENCES",
            "target_entity_type": "PROVISION_VERSION",
            "target_entity_id": "referenced",
        },
        "bad": {
            "edge_type": "REFERENCES",
            "target_entity_type": "PROVISION_VERSION",
            "target_entity_id": "unproved",
        },
    }
    graph = SimpleNamespace(
        nodes={}, edges=edges, outgoing={("PROVISION_VERSION", "v0"): ("good", "bad")}
    )
    monkeypatch.setattr(
        c1_content, "_content_semantic_source_proof_ok", lambda edge, nodes: edge is edges["good"]
    )
    candidates = [
        {"source_entity_id": value, "rank": i, "score": 1 / i} for i, value in enumerate(seeds, 1)
    ]
    candidates.extend(
        [
            {"source_entity_id": "referenced", "rank": 101, "score": 0.04},
            {"source_entity_id": "unproved", "rank": 102, "score": 0.04},
        ]
    )
    pool, receipt = c1_content._expand(
        SimpleNamespace(graph_config={}),
        graph,
        units,
        seeds,
        candidates,
        {value: ("seed", i // 10) if value in seeds else (value,) for i, value in enumerate(units)},
    )
    assert len(pool) == 100
    assert pool[:10] == seeds[:10]
    assert "referenced" in pool and "unproved" not in pool
    assert [row["edge_id"] for row in receipt["paths"]] == ["good"]


def test_article_diversity_does_not_merge_body_and_appendix_with_same_article_number():
    units = {
        sid: {"unit_id": sid, "provenance": {"artifact_id": "a"}}
        for sid in ("body", "body-clause", "appendix")
    }
    paths = {
        "body": ["CHAPTER:II", "ARTICLE:7"],
        "body-clause": ["CHAPTER:II", "ARTICLE:7", "CLAUSE:1"],
        "appendix": ["APPENDIX:V", "FORM:1027", "ARTICLE:7"],
    }
    engine = SimpleNamespace(
        metadata_by_unit_id={sid: {"structure": {"path": path}} for sid, path in paths.items()}
    )
    groups = c1_content._article_groups(engine, units)
    assert groups["body"] == groups["body-clause"] != groups["appendix"]
    candidates = [
        {"source_entity_id": sid, "rank": rank, "score": 1 / rank}
        for rank, sid in enumerate(units, 1)
    ]
    assert [row["source_entity_id"] for row in c1_content._diverse_seeds(candidates, groups)] == [
        "body",
        "appendix",
        "body-clause",
    ]


@pytest.mark.parametrize("proved_membership", [True, False])
def test_provision_reference_routes_only_through_proved_version_membership(
    monkeypatch, proved_membership
):
    units = dict.fromkeys(["source", "target"])
    edges = {
        "ref": {
            "edge_type": "REFERENCES",
            "target_entity_type": "PROVISION_IDENTITY",
            "target_entity_id": "identity:target",
        },
        "membership": {"edge_type": "HAS_VERSION", "target_entity_id": "target"},
    }
    graph = SimpleNamespace(
        nodes={},
        edges=edges,
        outgoing={
            ("PROVISION_VERSION", "source"): ["ref"],
            ("PROVISION_IDENTITY", "identity:target"): ["membership"],
        },
    )
    monkeypatch.setattr(c1_content, "_content_semantic_source_proof_ok", lambda *args: True)
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda *args: proved_membership)
    candidates = [
        {"source_entity_id": sid, "rank": i, "score": 1 / i} for i, sid in enumerate(units, 1)
    ]
    pool, receipt = c1_content._expand(
        SimpleNamespace(graph_config={}),
        graph,
        units,
        ["source"],
        candidates,
        {sid: (sid,) for sid in units},
    )
    assert ("target" in pool) is proved_membership
    assert receipt["edges_examined"] >= 2
    assert all(row["edge_ids"] == ["ref", "membership"] for row in receipt["paths"])


def _many_document_targets(monkeypatch, documents):
    seeds = [f"v{i}" for i in range(100)]
    targets = {document: [f"{document}:{i:03}" for i in range(100)] for document in documents}
    units = dict.fromkeys([*seeds, *(target for group in targets.values() for target in group)])
    edges, outgoing = {}, {("PROVISION_VERSION", seeds[0]): []}
    for document, members in targets.items():
        ref = f"ref:{document}"
        edges[ref] = {
            "edge_type": "REFERENCES",
            "target_entity_type": "DOCUMENT",
            "target_entity_id": document,
        }
        outgoing["PROVISION_VERSION", seeds[0]].append(ref)
        outgoing["DOCUMENT", document] = []
        for target in members:
            contains, version = f"contains:{target}", f"version:{target}"
            edges[contains] = {
                "edge_type": "CONTAINS",
                "target_entity_type": "PROVISION_IDENTITY",
                "target_entity_id": target,
            }
            edges[version] = {"edge_type": "HAS_VERSION", "target_entity_id": target}
            outgoing["DOCUMENT", document].append(contains)
            outgoing["PROVISION_IDENTITY", target] = [version]
    rows = {source_id: index for index, source_id in enumerate(units)}
    engine = SimpleNamespace(graph_config={"max_nodes_examined": 1000}, row_by_entity=rows)
    graph = SimpleNamespace(nodes={}, edges=edges, outgoing=outgoing)

    monkeypatch.setattr(c1_content, "_content_semantic_source_proof_ok", lambda *args: True)
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda *args: True)
    ordered_targets = [targets[document][i] for i in range(100) for document in documents]
    candidates = [
        {"source_entity_id": value, "rank": i, "score": 1 / i} for i, value in enumerate(seeds, 1)
    ]
    candidates += [
        {"source_entity_id": value, "rank": len(seeds) + i, "score": 1 / (20 + i)}
        for i, value in enumerate(ordered_targets, 1)
    ]
    groups = {
        value: ("seed", i // 10) if value in seeds else (value,) for i, value in enumerate(units)
    }
    return engine, graph, units, seeds, candidates, groups


def test_document_tail_cannot_flush_query_ranked_seeds_before_rerank(monkeypatch):
    engine, graph, units, seeds, candidates, groups = _many_document_targets(monkeypatch, ["doc"])
    pool, _receipt = c1_content._expand(engine, graph, units, seeds, candidates, groups)
    assert len(pool) == len(set(pool)) == 100
    assert seeds[10] in pool
    assert "doc:000" in pool
    assert "doc:099" not in pool


def test_document_edge_order_cannot_choose_which_document_monopolizes_pool(monkeypatch):
    engine, graph, units, seeds, candidates, groups = _many_document_targets(
        monkeypatch, ["A", "B"]
    )
    before, _receipt = c1_content._expand(engine, graph, units, seeds, candidates, groups)
    graph.outgoing["PROVISION_VERSION", seeds[0]].reverse()
    after, _receipt = c1_content._expand(engine, graph, units, seeds, candidates, groups)
    assert set(before) == set(after)
    assert "A:000" in before and "B:000" in before
    assert seeds[10] in before


@pytest.mark.parametrize(
    "reference_proved,structure_proved,edge_budget,node_budget,admit",
    [
        (True, True, 20, 20, True),
        (False, True, 20, 20, False),
        (True, False, 20, 20, False),
        (True, True, 1, 20, False),
        (True, True, 20, 1, False),
    ],
)
def test_document_reference_admits_only_query_ranked_source_bound_members(
    monkeypatch,
    reference_proved,
    structure_proved,
    edge_budget,
    node_budget,
    admit,
):
    seed, target, outside = "seed", "target", "outside"
    engine = SimpleNamespace(
        graph_config={
            "max_edges_examined": edge_budget,
            "max_nodes_examined": node_budget,
        }
    )
    edges = {
        "reference": {
            "edge_type": "REFERENCES",
            "source_entity_type": "PROVISION_VERSION",
            "source_entity_id": seed,
            "target_entity_type": "DOCUMENT",
            "target_entity_id": "document:target",
            "proved": reference_proved,
        },
        "contains": {
            "edge_type": "CONTAINS",
            "source_entity_type": "DOCUMENT",
            "source_entity_id": "document:target",
            "target_entity_type": "PROVISION_IDENTITY",
            "target_entity_id": "identity:target",
            "proved": structure_proved,
        },
        "version": {
            "edge_type": "HAS_VERSION",
            "source_entity_type": "PROVISION_IDENTITY",
            "source_entity_id": "identity:target",
            "target_entity_type": "PROVISION_VERSION",
            "target_entity_id": target,
            "proved": structure_proved,
        },
    }
    graph = SimpleNamespace(
        nodes={},
        edges=edges,
        outgoing={
            ("PROVISION_VERSION", seed): ["reference"],
            ("DOCUMENT", "document:target"): ["contains"],
            ("PROVISION_IDENTITY", "identity:target"): ["version"],
        },
    )
    monkeypatch.setattr(
        c1_content, "_content_semantic_source_proof_ok", lambda edge, nodes: edge["proved"]
    )
    monkeypatch.setattr(
        c1_content,
        "_content_structural_proof_ok",
        lambda edge, graph: edge["proved"],
        raising=False,
    )
    units = dict.fromkeys([seed, target, outside])
    candidates = [
        {"source_entity_id": value, "rank": rank, "score": 1 / rank}
        for rank, value in enumerate([seed, outside, target], 1)
    ]
    selected, expansion = c1_content._expand(
        engine,
        graph,
        units,
        [seed],
        candidates,
        {value: (value,) for value in units},
    )
    assert (target in selected) is admit
    assert seed in selected and outside not in selected
    assert expansion["edges_examined"] <= edge_budget
    assert expansion["nodes_examined"] <= node_budget
    if admit:
        assert expansion["paths"][0]["edge_ids"] == [
            "reference",
            "contains",
            "version",
        ]
    else:
        assert not expansion["paths"]


def test_seed_selection_covers_source_articles_before_repeated_units():
    candidates = [
        {"source_entity_id": f"v{i}", "rank": i + 1, "score": 1 / (i + 1)} for i in range(200)
    ]
    groups = {f"v{i}": ("same-article",) if i < 100 else (f"article-{i}",) for i in range(200)}
    selected = c1_content._diverse_seeds(candidates, groups)
    assert len(selected) == 100
    assert selected[0]["source_entity_id"] == "v0"
    assert len({groups[row["source_entity_id"]] for row in selected}) == 100
    assert selected[1]["fusion_rank"] == 101
    assert candidates[100]["rank"] == 101


@pytest.mark.parametrize("strong_target", [False, True])
def test_graph_requires_global_query_support_to_replace_unique_article(monkeypatch, strong_target):
    engine, graph, units, seeds, candidates, _ = _many_document_targets(monkeypatch, ["doc"])
    groups = {value: (value,) for value in units}
    for row in candidates:
        row["score"] = 1 / row["rank"]
    if strong_target:
        next(row for row in candidates if row["source_entity_id"] == "doc:000")["score"] = 0.05
    pool, receipt = c1_content._expand(engine, graph, units, seeds, candidates, groups)
    assert ("doc:000" in pool) is strong_target
    assert len(pool) == len({groups[value] for value in pool}) == 100
    assert set(seeds[:10]) <= set(pool)
    if not strong_target:
        assert pool == seeds
        assert any(
            row["reason"] == "NOT_BETTER_GLOBAL_QUERY_SUPPORT"
            for row in receipt["admission_decisions"]
        )


def test_graph_uses_global_tail_after_top100_without_fresh_document_scoring(monkeypatch):
    engine, graph, units, seeds, candidates, groups = _many_document_targets(monkeypatch, ["doc"])
    engine.dense = SimpleNamespace(retrieve=lambda *args, **kwargs: pytest.fail("chấm lại dense"))
    engine.bm25 = SimpleNamespace(retrieve=lambda *args, **kwargs: pytest.fail("chấm lại BM25"))
    tail = next(row for row in candidates if row["source_entity_id"] == "doc:000")
    assert tail["rank"] > 100
    tail["score"] = 0.04
    pool, receipt = c1_content._expand(engine, graph, units, seeds, candidates, groups)
    assert "doc:000" in pool
    assert receipt["query_supported_candidates"] == len(candidates)
    assert receipt["document_targets_scored"]["doc"] == 100


def test_c1_keeps_full_query_scores_while_public_channels_stay_top100(tmp_path, monkeypatch):
    from labor_law_rag.retrieval.dense import DenseRetriever

    index, _, _, _, _ = _indexed_c1(tmp_path, monkeypatch, candidate_count=130)
    engine = C1Pipeline(index)
    engine.dense = DenseRetriever(index / "dense", engine.metadata_dir)
    units = c1_content._content_units(engine)
    allowed = {engine.row_by_entity[value] for value in units}
    calls = {}
    for name in ("dense", "bm25"):
        retriever = getattr(engine, name)
        original = retriever.score_rows

        def tracked(question, *, eligible_row_ids, _name=name, _original=original):
            calls[_name] = calls.get(_name, 0) + 1
            assert eligible_row_ids == allowed
            return _original(question, eligible_row_ids=eligible_row_ids)

        monkeypatch.setattr(retriever, "score_rows", tracked)
    plan = {"explicit_document_refs": [], "explicit_provision_refs": []}
    channels, complete = c1_content._retrieve_channels(
        engine,
        "cobalt",
        plan,
        allowed,
        {sid: sid for sid in units},
    )
    assert calls == {"dense": 1, "bm25": 1}
    assert all(len(rows) <= 100 for rows in channels.values())
    assert len(complete) == len(units) > 100
    assert {row["source_entity_id"] for row in complete} == set(units)


def test_unit_fusion_does_not_assign_one_provisions_support_to_another():
    def hit(channel, rank, sid):
        return {
            "channel": channel,
            "rank": rank,
            "source_entity_id": sid,
            "unit_id": sid,
            "row_id": rank - 1,
            "score": 1 / rank,
        }

    channels = {
        "exact_reference": [],
        "dense": [hit("dense", 1, "dense-clause"), hit("dense", 2, "other")],
        "bm25": [hit("bm25", 1, "bm25-clause"), hit("bm25", 2, "other")],
    }
    fused = cast(Any, c1_content).weighted_rrf(
        *(channels[name] for name in ("exact_reference", "dense", "bm25"))
    )
    assert len(fused) == 3
    assert fused[0]["source_entity_id"] == "other"
    assert fused[0]["score"] == pytest.approx(3 / 62)
    assert all(
        hit is None or hit["source_entity_id"] == row["source_entity_id"]
        for row in fused
        for hit in row["channel_hits"].values()
    )
    assert channels["bm25"][0]["source_entity_id"] == "bm25-clause"


def test_graph_query_support_keeps_each_provisions_channel_support(monkeypatch):
    metadata = [
        {"row_id": i, "unit_id": sid, "source_entity_id": sid}
        for i, sid in enumerate(("dense-clause", "bm25-clause", "other"))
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
        "q",
        {},
        {0, 1, 2},
        {row["source_entity_id"]: row["source_entity_id"] for row in metadata},
    )
    support = {row["source_entity_id"]: row["score"] for row in complete}
    fused = cast(Any, c1_content).weighted_rrf(
        *(channels[name] for name in ("exact_reference", "dense", "bm25"))
    )
    assert len(complete) == 3
    assert support == {row["source_entity_id"]: row["score"] for row in fused}
    assert support["dense-clause"] > support["other"] > support["bm25-clause"]


def test_unit_channels_keep_budget_without_collapsing_source_namespaces(monkeypatch):
    metadata = [
        {
            "row_id": i,
            "unit_id": f"u{i}",
            "source_entity_id": f"v{i}",
            "structure": {"path": ["ARTICLE:7", "CLAUSE:1"]},
            "provenance": {"artifact_id": f"source{i}"},
        }
        for i in range(200)
    ]
    engine = SimpleNamespace(
        metadata_dir=None,
        metadata_by_row_id={r["row_id"]: r for r in metadata},
        dense=SimpleNamespace(
            metadata=metadata,
            score_rows=lambda *args, **kwargs: {i: 1 / (i + 1) for i in range(200)},
        ),
        bm25=SimpleNamespace(metadata=metadata, score_rows=lambda *args, **kwargs: {}),
    )
    monkeypatch.setattr(c1_content, "retrieve_exact_reference_seeds", lambda *args, **kwargs: [])
    channels, complete = c1_content._retrieve_channels(
        engine,
        "Hỏi",
        {},
        set(range(200)),
        {row["source_entity_id"]: row["source_entity_id"] for row in metadata},
    )
    fused = cast(Any, c1_content).weighted_rrf(
        *(channels[name] for name in ("exact_reference", "dense", "bm25"))
    )
    assert len(fused) == len({row["source_entity_id"] for row in fused}) == 100
    assert {"v0", "v1"} <= {row["source_entity_id"] for row in fused}
    assert len(complete) == 200
    assert channels["bm25"] == channels["exact_reference"] == []


def test_context_groups_keep_legacy_clauses_forms_and_artifacts_separate():
    paths = {
        "clause": ["SECTION:I", "CLAUSE:3"],
        "point": ["SECTION:I", "CLAUSE:3", "POINT:a"],
        "form": ["APPENDIX:A", "FORM:1"],
        "field": ["APPENDIX:A", "FORM:1", "FORM_FIELD:2"],
        "other-form": ["APPENDIX:A", "FORM:2"],
        "other-source": ["SECTION:I", "CLAUSE:3"],
    }
    units = {
        sid: {"unit_id": sid, "provenance": {"artifact_id": "b" if sid == "other-source" else "a"}}
        for sid in paths
    }
    engine = SimpleNamespace(
        metadata_by_unit_id={sid: {"structure": {"path": path}} for sid, path in paths.items()}
    )
    groups = c1_content._article_groups(engine, units)
    assert groups["clause"] == groups["point"] != groups["other-source"]
    assert groups["form"] == groups["field"] != groups["other-form"]
