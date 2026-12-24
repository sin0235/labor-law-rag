"""Kiểm đường Action/relation từ bundle nhỏ đến context và verifier."""

import hashlib
from copy import deepcopy
from typing import Any, cast

import pytest

from labor_law_rag.generation.verifier import validate_bound_context
from labor_law_rag.temporal.support_evidence import support_segments
from tests.integration import test_c1_full_pipeline as full
from tests.integration import test_c1_pipeline as fixtures


@pytest.fixture
def support_pipeline(tmp_path, monkeypatch):
    rewrite = fixtures._rewrite_units

    def with_support(path, rows):
        source = next(row for row in rows if row["unit_type"] == "PROVISION_VERSION")
        for kind, entity_type, ident in [
            ("LEGISLATIVE_ACTION", "LEGISLATIVE_ACTION", "action-support"),
            ("RELATION_SUMMARY", "RELATION", "relation-support"),
        ]:
            unit = deepcopy(source)
            text = source["text_raw"][:6]
            unit.update(
                unit_id=ident,
                source_entity_id=ident,
                source_entity_type=entity_type,
                unit_type=kind,
                text_raw=text,
                verification_status="VERIFIED_LEGISLATIVE_TRANSITION"
                if kind == "LEGISLATIVE_ACTION"
                else "VERIFIED",
            )
            unit.pop("source_content_verification", None)
            unit["provenance"]["source_span"] = {"start": 0, "end": 6, "text": text}
            unit["context_header"] = source["context_header"].replace(
                "[UNIT_TYPE] PROVISION_VERSION", f"[UNIT_TYPE] {kind}"
            )
            unit["retrieval_text"] = f"{unit['context_header']}\n[TEXT] {text}"
            unit["content_hash"] = hashlib.sha256(unit["retrieval_text"].encode()).hexdigest()
            if kind == "LEGISLATIVE_ACTION":
                unit.update(
                    action_type="AMEND",
                    target_entity_type="DOCUMENT",
                    target_entity_id="doc-target",
                    asserted_by_provision_id="asserting-provision",
                    creates_version_id="version-001",
                    ends_version_id="version-000",
                )
                unit["temporal"] = {
                    "effective_date": "2025-01-01",
                    "effective_date_bound_state": "KNOWN",
                    "legal_interval": None,
                }
            rows.append(unit)
        return rewrite(path, rows)

    monkeypatch.setattr(fixtures, "_rewrite_units", with_support)
    pipeline, graph, _units_path, _rows, versions = cast(Any, full.full_pipeline).__wrapped__(
        tmp_path, monkeypatch
    )
    source, target = versions[:2]
    graph.nodes[("PROVISION_VERSION", source["source_entity_id"])]["provision_id"] = (
        "asserting-provision"
    )
    action = pipeline.units_by_entity["action-support"]
    graph.nodes[("LEGISLATIVE_ACTION", "action-support")] = {
        "entity_type": "LEGISLATIVE_ACTION",
        "entity_id": "action-support",
        "verification_status": "VERIFIED",
        **{
            key: action[key]
            for key in (
                "action_type",
                "target_entity_type",
                "target_entity_id",
                "asserted_by_provision_id",
                "creates_version_id",
                "ends_version_id",
            )
        },
        "effective_date": "2025-01-01",
        "effective_date_bound_state": "KNOWN",
    }
    reference = next(
        edge
        for edge in graph.edges.values()
        if edge["target_entity_id"] == target["source_entity_id"]
    )
    reference["relation_id"] = "relation-support"
    create = {
        **deepcopy(reference),
        "edge_id": "creates-support",
        "edge_type": "CREATES_VERSION",
        "source_entity_type": "LEGISLATIVE_ACTION",
        "source_entity_id": "action-support",
        "source_version_id": source["source_entity_id"],
        "source_content_verification": deepcopy(source["source_content_verification"]),
    }
    create.pop("relation_id", None)
    graph.edges[create["edge_id"]] = create
    ends = {
        **deepcopy(create),
        "edge_id": "ends-support",
        "edge_type": "ENDS_VERSION",
        "target_entity_id": source["source_entity_id"],
    }
    graph.edges[ends["edge_id"]] = ends
    graph.outgoing[("LEGISLATIVE_ACTION", "action-support")] = [create["edge_id"], ends["edge_id"]]
    graph.incoming.setdefault(("PROVISION_VERSION", source["source_entity_id"]), []).append(
        ends["edge_id"]
    )
    graph.incoming.setdefault(("PROVISION_VERSION", target["source_entity_id"]), []).append(
        create["edge_id"]
    )
    seed = pipeline.bm25.retrieve("cobalt")[0]
    row_id = pipeline.row_by_entity["action-support"]
    action_hit = {
        **seed,
        "rank": 2,
        "row_id": row_id,
        "unit_id": "action-support",
        "source_entity_id": "action-support",
        "score": 2.0,
    }
    monkeypatch.setattr(pipeline.bm25, "retrieve", lambda *_args, **_options: [seed, action_hit])
    return pipeline, graph, action


def test_verified_history_support_is_reranked_cited_and_verified(support_pipeline):
    pipeline, _graph, _action = support_pipeline
    result = pipeline.retrieve(
        "Lịch sử thay đổi Điều 10 Nghị định 45/2013/NĐ-CP từ ngày 2024-01-01 đến ngày 2025-01-01?",
        mode="full",
    )
    assert result["status"] == "RETRIEVAL_COMPLETE"
    ranked = {row["unit_id"] for row in result["reranked_candidates"]}
    assert {"action-support", "relation-support"} <= ranked
    context = result["generator_context"]
    supports = [row for row in context["evidence"] if "entity_type" in row["citation"]]
    assert {row["citation"]["entity_type"] for row in supports} == {
        "LEGISLATIVE_ACTION",
        "RELATION",
    }
    assert all(row["citation"]["version_id"] is None for row in supports)
    validate_bound_context(context, result["evidence_packet"])


def test_support_mask_works_with_all_three_real_channels(support_pipeline, monkeypatch):
    from labor_law_rag.retrieval.bm25 import BM25Retriever
    from labor_law_rag.retrieval.dense import DenseRetriever
    from labor_law_rag.retrieval.exact_reference import retrieve_exact_reference_seeds

    pipeline, _graph, _action = support_pipeline
    pipeline.bm25 = BM25Retriever(pipeline.index_dir / "sparse", pipeline.metadata_dir)
    pipeline.dense = DenseRetriever(pipeline.index_dir / "dense", pipeline.metadata_dir)
    monkeypatch.setattr(
        full.c1_pipeline, "retrieve_exact_reference_seeds", retrieve_exact_reference_seeds
    )
    result = pipeline.retrieve(
        "Lịch sử thay đổi Điều 10 Nghị định 45/2013/NĐ-CP từ ngày 2024-01-01 đến ngày 2025-01-01?",
        mode="full",
    )
    assert result["status"] == "RETRIEVAL_COMPLETE"
    allowed = set(result["eligibility"]["eligible_row_ids"])
    for hits in result["channels"].values():
        assert all(hit["row_id"] in allowed for hit in hits)
    assert {"action-support", "relation-support"} <= {
        row["unit_id"] for row in result["reranked_candidates"]
    }
    assert len(result["reranked_candidates"]) <= 100


@pytest.mark.parametrize(
    "field", ["effective_date", "source_span", "span_offset", "target", "missing_endpoint"]
)
def test_history_support_rejects_unknown_time_or_tampered_binding(support_pipeline, field):
    pipeline, graph, action = support_pipeline
    if field == "effective_date":
        action["temporal"]["effective_date_bound_state"] = "UNKNOWN"
    elif field == "source_span":
        action["provenance"]["source_span"]["text"] = "invented"
    elif field == "span_offset":
        action["provenance"]["source_span"]["start"] = 2
    elif field == "target":
        graph.nodes[("LEGISLATIVE_ACTION", "action-support")]["target_entity_id"] = "wrong-target"
    else:
        graph.edges["ends-support"]["verification_status"] = "CANDIDATE"
    # Không cho channel giả trả hit mà gate đã loại.
    row_id = pipeline.row_by_entity["action-support"]
    hits = pipeline.bm25.retrieve("cobalt")
    pipeline.bm25.retrieve = lambda *_args, **options: [
        hit for hit in hits if hit["row_id"] in options["eligible_row_ids"]
    ]
    result = pipeline.retrieve(
        "Lịch sử thay đổi Điều 10 Nghị định 45/2013/NĐ-CP từ ngày 2024-01-01 đến ngày 2025-01-01?",
        mode="full",
    )
    assert row_id not in result["eligibility"]["eligible_row_ids"]
    assert "action-support" not in {row["unit_id"] for row in result["reranked_candidates"]}


def test_action_event_is_not_an_open_ended_effectivity_interval(support_pipeline):
    _pipeline, _graph, action = support_pipeline
    issue = {"legal_interval": {"start": "2024-01-01", "end": "2025-01-01"}}
    segments, reason = support_segments(action, issue, "2026-09-04")
    assert reason is None
    assert segments == [{"start_inclusive": "2025-01-01", "end_exclusive": "2025-01-02"}]


def test_relation_time_must_match_verified_edge_before_scoring(support_pipeline):
    pipeline, graph, _action = support_pipeline
    edge = next(row for row in graph.edges.values() if row.get("relation_id") == "relation-support")
    edge["valid_to"] = "2024-01-01"
    result = pipeline.retrieve(
        "Lịch sử thay đổi Điều 10 Nghị định 45/2013/NĐ-CP từ ngày 2024-01-01 đến ngày 2025-01-01?",
        mode="full",
    )
    assert (
        pipeline.row_by_entity["relation-support"] not in result["eligibility"]["eligible_row_ids"]
    )
    assert "relation-support" not in {row["unit_id"] for row in result["reranked_candidates"]}


def test_history_event_connects_adjacent_versions_without_inventing_overlap(support_pipeline):
    from labor_law_rag.retrieval.graph import (
        _content_history_window,
        prepare_query_eligibility_context,
    )
    from labor_law_rag.retrieval.query_compiler import compile_query
    from labor_law_rag.temporal.applicability import produce_applicability

    pipeline, graph, _action = support_pipeline
    plan = compile_query(
        "Lịch sử thay đổi Điều 10 Nghị định 45/2013/NĐ-CP từ ngày 2024-01-01 đến ngày 2025-01-01?"
    )
    ends, creates = graph.edges["ends-support"], graph.edges["creates-support"]
    old = pipeline.units_by_entity[ends["target_entity_id"]]
    new = pipeline.units_by_entity[creates["target_entity_id"]]
    old["temporal"]["legal_interval"]["valid_to"] = "2025-01-01"
    new["temporal"]["legal_interval"]["valid_from"] = "2025-01-01"
    units_hash = pipeline.index_input_hashes["logical_retrieval_units_sha256"]
    receipt = produce_applicability(
        plan,
        pipeline.units,
        None,
        snapshot_cutoff=pipeline.snapshot_cutoff,
        units_sha256=units_hash,
    )["receipt"]
    context = prepare_query_eligibility_context(
        plan,
        pipeline.units,
        receipt,
        snapshot_cutoff=pipeline.snapshot_cutoff,
        units_sha256=units_hash,
    )
    assert _content_history_window(
        ends, graph, plan, context, "issue-1", ("2024-01-01", "2025-01-01")
    ) == ("2025-01-01", "2025-01-02")
    assert _content_history_window(
        creates, graph, plan, context, "issue-1", ("2025-01-01", "2025-01-02")
    ) == ("2025-01-01", "2025-01-02")
