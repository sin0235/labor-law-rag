"""Nhánh nội dung không được làm biến đổi gate hoặc dữ liệu normative."""

import copy
from functools import partial
from types import SimpleNamespace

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
    engine.reranker = _TrackingReranker()
    result = engine.retrieve_content("cobalt hợp đồng lao động là gì?")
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
        engine.retrieve_content("cobalt là gì?")


@pytest.mark.parametrize("tamper", ["text", "unit_id", "source_entity_id", "reranker_score"])
def test_content_rejects_corrupted_reranker_result(tmp_path, monkeypatch, tamper):
    index, _, _, _, _ = _indexed_c1(tmp_path, monkeypatch)
    engine = C1Pipeline(index)
    monkeypatch.setattr(
        engine, "_load_content_graph", lambda: SimpleNamespace(nodes={}, edges={}, outgoing={})
    )
    engine.graph_config = {}

    class Corrupt(_TrackingReranker):
        def rerank(self, question, windows):
            result = super().rerank(question, windows)
            result[0][tamper] = float("nan") if tamper == "reranker_score" else "changed"
            return result

    engine.reranker = Corrupt()
    with pytest.raises(ValueError, match="mapping/text"):
        engine.retrieve_content("cobalt là gì?")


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
    pool, receipt = c1_content._expand(
        SimpleNamespace(graph_config={}),
        graph,
        units,
        seeds,
        "cobalt",
        {},
    )
    assert len(pool) == 100
    assert pool[:10] == seeds[:10]
    assert "referenced" in pool and "unproved" not in pool
    assert [row["edge_id"] for row in receipt["paths"]] == ["good"]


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

    def channels(_engine, _question, _plan, allowed):
        members = sorted(source_id for source_id, row_id in rows.items() if row_id in allowed)
        return {
            channel: [
                {"channel": channel, "source_entity_id": target, "rank": rank, "score": 1.0 / rank}
                for rank, target in enumerate(members, 1)
            ]
            for channel in ("exact_reference", "dense", "bm25")
        }

    monkeypatch.setattr(c1_content, "_retrieve_channels", channels)
    monkeypatch.setattr(c1_content, "_content_semantic_source_proof_ok", lambda *args: True)
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda *args: True)
    return engine, graph, units, seeds


def test_document_tail_cannot_flush_query_ranked_seeds_before_rerank(monkeypatch):
    engine, graph, units, seeds = _many_document_targets(monkeypatch, ["doc"])
    pool, _receipt = c1_content._expand(engine, graph, units, seeds, "cobalt", {})
    assert len(pool) == len(set(pool)) == 100
    assert seeds[10] in pool
    assert "doc:000" in pool
    assert "doc:099" not in pool


def test_document_edge_order_cannot_choose_which_document_monopolizes_pool(monkeypatch):
    engine, graph, units, seeds = _many_document_targets(monkeypatch, ["A", "B"])
    before, _receipt = c1_content._expand(engine, graph, units, seeds, "cobalt", {})
    graph.outgoing["PROVISION_VERSION", seeds[0]].reverse()
    after, _receipt = c1_content._expand(engine, graph, units, seeds, "cobalt", {})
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
def test_document_reference_scores_only_source_bound_members(
    tmp_path,
    monkeypatch,
    reference_proved,
    structure_proved,
    edge_budget,
    node_budget,
    admit,
):
    index, _, _, _, _ = _indexed_c1(tmp_path, monkeypatch, candidate_count=3)
    engine = C1Pipeline(index)
    seed, target, outside = sorted(c1_content._content_units(engine))
    target_row = engine.row_by_entity[target]
    masks = []

    def retrieve(channel, question, *, eligible_row_ids, limit):
        masks.append(set(eligible_row_ids))
        source_id = target if eligible_row_ids == {target_row} else seed
        row_id = engine.row_by_entity[source_id]
        row = engine.metadata_by_row_id[row_id]
        return [
            {
                "channel": channel,
                "row_id": row_id,
                "unit_id": row["unit_id"],
                "source_entity_id": source_id,
                "rank": 1,
                "score": 1.0,
            }
        ]

    engine.dense = SimpleNamespace(retrieve=partial(retrieve, "dense"))
    engine.bm25 = SimpleNamespace(retrieve=partial(retrieve, "bm25"))
    engine.reranker = _TrackingReranker()
    engine.graph_config = {"max_edges_examined": edge_budget, "max_nodes_examined": node_budget}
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
    monkeypatch.setattr(engine, "_load_content_graph", lambda: graph)
    monkeypatch.setattr(c1_content, "retrieve_exact_reference_seeds", lambda *a, **k: [])
    monkeypatch.setattr(
        c1_content, "_content_semantic_source_proof_ok", lambda edge, nodes: edge["proved"]
    )
    monkeypatch.setattr(
        c1_content,
        "_content_structural_proof_ok",
        lambda edge, graph: edge["proved"],
        raising=False,
    )
    result = engine.retrieve_content("cobalt quy định của văn bản dẫn chiếu?")
    selected = {row["source_entity_id"] for row in result["reranked_candidates"]}
    assert (target in selected) is admit
    assert seed in selected and outside not in selected
    assert result["graph_expansion"]["edges_examined"] <= edge_budget
    assert result["graph_expansion"]["nodes_examined"] <= node_budget
    if admit:
        assert {target_row} in masks
        assert result["graph_expansion"]["paths"][0]["edge_ids"] == [
            "reference",
            "contains",
            "version",
        ]
    else:
        assert {target_row} not in masks
