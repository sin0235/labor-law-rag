"""Kiểm chứng đường C1 full bằng index nhỏ và cạnh dẫn chiếu có proof nguồn."""

import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from labor_law_rag.generation.qa import QAPipeline
from labor_law_rag.generation.verifier import NLIVerdict
from labor_law_rag.retrieval import C1Pipeline, C1PipelineError, c1_pipeline
from labor_law_rag.retrieval.graph import GraphInputError, GraphStore
from labor_law_rag.retrieval.query_compiler import compile_query
from tests.integration import test_c1_pipeline as fixtures


class Tokenizer:
    def encode(self, text, **_options):
        return list(text.encode())


@pytest.fixture
def full_pipeline(tmp_path, monkeypatch):
    original = fixtures._verified_version

    def with_proof(unit, **options):
        original(unit, **options)
        provenance = unit["provenance"]
        provenance["official_source_url"] = "https://vbpl.example.test/fixture"
        unit["source_content_verification"] = {
            "status": "SOURCE_CONTENT_VERIFIED",
            "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
            "artifact_id": provenance["artifact_id"],
            "artifact_sha256": provenance["artifact_sha256"],
            "source_content_sha256": provenance["source_content_hash"],
            "source_locator": provenance["source_locator"],
            "version_content_sha256": hashlib.sha256(unit["text_raw"].encode()).hexdigest(),
            "source_element_indexes": [0],
        }
        return unit

    monkeypatch.setattr(fixtures, "_verified_version", with_proof)
    index, units_path, rows, units_hash, _ = fixtures._indexed_c1(
        tmp_path, monkeypatch, candidate_count=3
    )
    versions = [row for row in rows if row["unit_type"] == "PROVISION_VERSION"]
    nodes = {}
    for unit in versions:
        proof = unit["source_content_verification"]
        ident = unit["source_entity_id"]
        nodes[("PROVISION_VERSION", ident)] = {
            "entity_type": "PROVISION_VERSION",
            "entity_id": ident,
            "snapshot_id": "snapshot_2026-09-04",
            "text_raw": unit["text_raw"],
            "content_hash": proof["version_content_sha256"],
            "retrieval_content_hash": unit["content_hash"],
            "source_content_verification": deepcopy(proof),
            "artifact_id": proof["artifact_id"],
            "artifact_locator": proof["source_locator"],
            "source_content_hash": proof["source_content_sha256"],
        }
        nodes[("SOURCE_ARTIFACT", proof["artifact_id"])] = {
            "entity_type": "SOURCE_ARTIFACT",
            "entity_id": proof["artifact_id"],
            "sha256": proof["artifact_sha256"],
        }
    source = versions[0]
    proof = source["source_content_verification"]
    edges = {}
    for target in versions[1:]:
        ident = "reference-" + target["source_entity_id"]
        edges[ident] = {
            "edge_id": ident,
            "edge_type": "REFERENCES",
            "source_entity_type": "PROVISION_VERSION",
            "source_entity_id": source["source_entity_id"],
            "target_entity_type": "PROVISION_VERSION",
            "target_entity_id": target["source_entity_id"],
            "snapshot_id": "snapshot_2026-09-04",
            "verification_status": "VERIFIED",
            "source_version_binding_status": "BOUND",
            "source_version_id": source["source_entity_id"],
            "source_span_start": 0,
            "source_span_end": 6,
            "source_span_text": source["text_raw"][:6],
            "source_content_verification": deepcopy(proof),
            "artifact_id": proof["artifact_id"],
            "artifact_locator": proof["source_locator"],
            "source_content_hash": proof["source_content_sha256"],
            "reference_text": source["text_raw"][:6],
            "reference_kind": "EXPLICIT",
            "valid_from": "2020-01-01",
            "valid_to": "2026-01-01",
            "start_bound_state": "KNOWN",
            "end_bound_state": "KNOWN",
        }
    outgoing, incoming = {}, {}
    for edge in edges.values():
        source_key = (edge["source_entity_type"], edge["source_entity_id"])
        target_key = (edge["target_entity_type"], edge["target_entity_id"])
        outgoing.setdefault(source_key, []).append(edge["edge_id"])
        incoming.setdefault(target_key, []).append(edge["edge_id"])
    manifest = {
        "graph_role": "CONTENT_QUERY_SCOPED",
        "graph_snapshot_id": "snapshot_2026-09-04",
        "snapshot_cutoff": "2026-09-04",
        "logical_units_sha256": units_hash,
    }
    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    (graph_dir / "manifest.json").write_text(json.dumps(manifest))
    graph = GraphStore(manifest, nodes, edges, outgoing, incoming)
    monkeypatch.setattr(GraphStore, "load", lambda *_args, **_options: graph)
    monkeypatch.setattr(c1_pipeline, "B0Reranker", fixtures._TrackingReranker)
    pipeline = C1Pipeline(
        index,
        graph_dir=graph_dir,
        graph_config={"max_hops": 2, "max_nodes": 100, "candidate_budget": 100},
        context_token_budget=4096,
        context_tokenizer=Tokenizer(),
    )
    # Chỉ seed một version để các version khác buộc đi qua graph thật.
    hits = pipeline.bm25.retrieve("cobalt", eligible_row_ids=set(pipeline.metadata_by_row_id))
    seed_hits = [hit for hit in hits if hit["source_entity_id"] == source["source_entity_id"]]
    assert seed_hits
    monkeypatch.setattr(pipeline.bm25, "retrieve", lambda *_args, **_options: seed_hits)
    monkeypatch.setattr(pipeline, "dense", SimpleNamespace(retrieve=lambda *_args, **_options: []))
    monkeypatch.setattr(c1_pipeline, "retrieve_exact_reference_seeds", lambda *_args, **_opts: [])
    return pipeline, graph, units_path, rows, versions


def _retrieve(inputs, statuses=("TRUE", "TRUE", "TRUE"), *, qa=False):
    pipeline, _graph, units_path, rows, versions = inputs
    question = "Điều 10 Nghị định 45/2013/NĐ-CP quy định gì?"
    plan = compile_query(question, legal_as_of="2025-01-01")
    issue_id = plan["issues"][0]["issue_id"]
    _plan, receipt = fixtures._decision_envelope(
        pipeline,
        question,
        units_path,
        rows,
        [(issue_id, unit["source_entity_id"], status) for unit, status in zip(versions, statuses)],
        legal_as_of="2025-01-01",
    )
    if not qa:
        return pipeline.retrieve(
            question, mode="full", legal_as_of="2025-01-01", applicability_decisions=receipt
        )

    def generate(context, **_options):
        evidence = context["evidence"][0]
        return json.dumps(
            {
                "claims": [
                    {
                        "claim_id": "claim-1",
                        "claim_type": "RULE",
                        "text": evidence["text"],
                        "evidence_ids": [row["evidence_id"] for row in context["evidence"]],
                        "case_fact_ids": [],
                        "issue_ids": [issue_id],
                        "depends_on": [],
                    }
                ]
            }
        )

    scores = {"entailment": 0.99, "neutral": 0.01, "contradiction": 0.0}
    generator = SimpleNamespace(
        generate=generate,
        count_evidence_tokens=lambda ctx: len(
            "".join(row["text"] for row in ctx["evidence"]).encode()
        ),
    )
    verifier = SimpleNamespace(
        model_info={},
        score=lambda *_args, **_options: NLIVerdict(
            label="entailment",
            scores=scores,
            windows=[{"token_start": 0, "token_end": 3, "scores": scores}],
            coverage={"all_tokens_covered": True, "token_count": 3, "window_count": 1},
        ),
    )
    return QAPipeline(pipeline, system="C1", generator=generator, semantic_verifier=verifier).run(
        question, legal_as_of="2025-01-01", applicability_decisions=receipt
    )


def test_full_c1_resolves_source_title_with_year_and_assigns_direct_rule(full_pipeline):
    pipeline, _graph, units_path, rows, versions = full_pipeline
    question = "Điều 10 của Nghị định mẫu 2013 quy định gì?"
    assert "Nghị định mẫu 2013" in pipeline.document_aliases["45/2013/NĐ-CP"]
    issue_id = "issue-1"
    _, decisions = fixtures._decision_envelope(
        pipeline,
        question,
        units_path,
        rows,
        [(issue_id, unit["source_entity_id"], "TRUE") for unit in versions],
        legal_as_of="2025-01-01",
    )
    result = pipeline.retrieve(
        question, mode="full", legal_as_of="2025-01-01", applicability_decisions=decisions
    )
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["query_plan"]["explicit_provision_refs"][0]["document_number"] == "45/2013/NĐ-CP"
    assert result["selection"]["missing_issue_roles"] == []


def test_full_c1_reports_ambiguous_document_instead_of_missing_evidence_role(full_pipeline):
    pipeline = full_pipeline[0]
    result = pipeline.retrieve(
        "Điều 10 của Nghị định mẫu quy định gì?",
        mode="full",
        legal_as_of="2025-01-01",
        document_aliases={"45/2013/NĐ-CP": ["Nghị định mẫu"], "46/2013/NĐ-CP": ["Nghị định mẫu"]},
    )
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "AMBIGUOUS_DOCUMENT_ALIAS"
    assert result["end_stage"] == "QUERY_COMPILER"


def _expired_copy_under(pipeline, number):
    unit = deepcopy(next(iter(pipeline.units_by_document["45/2013/NĐ-CP"])))
    unit["temporal"]["legal_interval"].update(valid_from="2000-01-01", valid_to="2010-01-01")
    return {number: [unit]}


def test_full_c1_resolves_shared_alias_to_the_document_in_force(full_pipeline, monkeypatch):
    pipeline = full_pipeline[0]
    units = {
        **pipeline.units_by_document,
        **_expired_copy_under(pipeline, "46/2013/NĐ-CP"),
    }
    monkeypatch.setattr(pipeline, "units_by_document", units)
    result = pipeline.retrieve(
        "Điều 10 của Nghị định mẫu quy định gì?",
        mode="full",
        legal_as_of="2025-01-01",
        document_aliases={"45/2013/NĐ-CP": ["Nghị định mẫu"], "46/2013/NĐ-CP": ["Nghị định mẫu"]},
    )
    plan = result["query_plan"]
    assert result.get("reason_code") != "AMBIGUOUS_DOCUMENT_ALIAS"
    assert not any(row["reason"] == "AMBIGUOUS_DOCUMENT_ALIAS" for row in plan["unresolved_fields"])
    assert [row["number"] for row in plan["explicit_document_refs"]] == ["45/2013/NĐ-CP"]
    assert plan["explicit_provision_refs"][0]["document_number"] == "45/2013/NĐ-CP"
    assert plan["alias_resolutions"] == [
        {
            "candidates": ["45/2013/NĐ-CP", "46/2013/NĐ-CP"],
            "resolved_number": "45/2013/NĐ-CP",
            "basis": "DOCUMENT_IN_FORCE_AT_LEGAL_AS_OF",
            "legal_as_of": "2025-01-01",
        }
    ]


def test_full_c1_keeps_alias_ambiguous_when_an_issue_has_no_legal_time(full_pipeline, monkeypatch):
    pipeline = full_pipeline[0]
    monkeypatch.setattr(
        pipeline,
        "units_by_document",
        {**pipeline.units_by_document, **_expired_copy_under(pipeline, "46/2013/NĐ-CP")},
    )
    result = pipeline.retrieve(
        "Điều 10 của Nghị định mẫu tại ngày 2025-01-01 quy định gì? Thủ tục nộp hồ sơ thế nào?",
        mode="full",
        document_aliases={"45/2013/NĐ-CP": ["Nghị định mẫu"], "46/2013/NĐ-CP": ["Nghị định mẫu"]},
    )
    plan = result["query_plan"]
    assert "alias_resolutions" not in plan
    assert any(row["reason"] == "AMBIGUOUS_DOCUMENT_ALIAS" for row in plan["unresolved_fields"])


def test_full_c1_keeps_resolved_issue_evidence_when_another_issue_needs_time(full_pipeline):
    pipeline = full_pipeline[0]
    question = (
        "Điều 10 Nghị định 45/2013/NĐ-CP tại ngày 2025-01-01 quy định gì? "
        "Thủ tục nộp hồ sơ thế nào?"
    )
    result = pipeline.retrieve(question, mode="full")
    assert result["status"] == "NEED_TIME_CLARIFICATION"
    assert result["end_stage"] == "CONTEXT_PROJECTION"
    assert result["issue_clarifications"] == [
        {
            "issue_id": "issue-2",
            "status": "NEED_TIME_CLARIFICATION",
            "reason_code": "MISSING_LEGAL_TIME",
        }
    ]
    assert result["generator_context"]["evidence"]
    assert all(row["issue_ids"] == ["issue-1"] for row in result["generator_context"]["evidence"])
    assert all(
        "issue-2" not in issues for issues in result["eligibility"]["issue_ids_by_row_id"].values()
    )
    packets = result["evidence_packet"]["issue_packets"]
    assert packets[1]["status"] == "UNSUPPORTED"
    assert packets[1]["evidence_nodes"] == []
    assert packets[1]["paths"] == []
    assert packets[1]["discovery_paths"] == []

    def never_generate(*_args, **_options):
        raise AssertionError("không sinh câu trả lời đủ khi còn ý thiếu thời điểm")

    qa = QAPipeline(pipeline, system="C1", generator=SimpleNamespace(generate=never_generate)).run(
        question
    )
    assert qa["response"]["status"] == "NEED_TIME_CLARIFICATION"


def test_full_c1_scopes_ambiguous_document_to_its_issue(full_pipeline):
    result = full_pipeline[0].retrieve(
        "Điều 10 của Nghị định mẫu quy định gì? Điều 10 Nghị định 45/2013/NĐ-CP quy định gì?",
        mode="full",
        legal_as_of="2025-01-01",
        document_aliases={"45/2013/NĐ-CP": ["Nghị định mẫu"], "46/2013/NĐ-CP": ["Nghị định mẫu"]},
    )
    assert result["reason_code"] == "AMBIGUOUS_DOCUMENT_ALIAS"
    assert result["end_stage"] == "CONTEXT_PROJECTION"
    assert result["generator_context"]["evidence"]
    assert all(row["issue_ids"] == ["issue-2"] for row in result["generator_context"]["evidence"])


def test_full_c1_does_not_drop_ambiguous_document_from_shared_question_context(full_pipeline):
    result = full_pipeline[0].retrieve(
        "Nghị định mẫu. Điều 10 quy định gì? Điều 11 quy định gì?",
        mode="full",
        legal_as_of="2025-01-01",
        document_aliases={"45/2013/NĐ-CP": ["Nghị định mẫu"], "46/2013/NĐ-CP": ["Nghị định mẫu"]},
    )
    assert result["reason_code"] == "AMBIGUOUS_DOCUMENT_ALIAS"
    assert result["end_stage"] == "QUERY_COMPILER"


def test_full_c1_gives_each_issue_its_own_graph_work_limit(full_pipeline):
    pipeline = full_pipeline[0]
    pipeline.graph_config.update(max_nodes_examined=1, max_edges_examined=1)
    result = pipeline.retrieve(
        "Điều 10 Nghị định 45/2013/NĐ-CP quy định gì? Điều 11 Nghị định 45/2013/NĐ-CP quy định gì?",
        mode="full",
        legal_as_of="2025-01-01",
    )
    packets = result["evidence_packet"]["issue_packets"]
    first, second = [packet["budget"]["work_budget"] for packet in packets]
    assert first["start"] == second["start"] == {"nodes_examined": 0, "edges_examined": 0}
    assert second["end"]["nodes_examined"] <= 1
    assert second["end"]["edges_examined"] <= 1
    assert any(row["reason_code"] == "LOOKUP_BUDGET_EXHAUSTED" for row in packets[1]["diagnostics"])
    assert result["status"] == "INSUFFICIENT_EVIDENCE"


def test_full_c1_packet_rejects_tampered_graph_work_counters(full_pipeline, monkeypatch):
    captured = []
    validate = c1_pipeline.validate_packet

    def capture(packet, *args, **kwargs):
        validate(packet, *args, **kwargs)
        captured.append((deepcopy(packet), args, kwargs))

    monkeypatch.setattr(c1_pipeline, "validate_packet", capture)
    _retrieve(full_pipeline)
    packet, args, kwargs = captured[0]
    work = packet["budget"]["work_budget"]
    work["end"]["edges_examined"] = work["max_edges_examined"] + 1
    with pytest.raises(GraphInputError, match="INVALID_PACKET_BUDGET"):
        validate(packet, *args, **kwargs)


def test_full_c1_traverses_verified_reference_and_projects_bound_context(full_pipeline):
    result = _retrieve(full_pipeline)
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["end_stage"] == "CONTEXT_PROJECTION"
    assert result["stages"] == [
        "QUERY_COMPILER",
        "ELIGIBILITY",
        "CHANNELS",
        "RRF",
        "GRAPH_EXPANSION",
        "RERANKER",
        "EVIDENCE_SELECTION",
        "CONTEXT_PROJECTION",
    ]
    assert len(result["reranked_candidates"]) == 3
    packet = result["evidence_packet"]
    assert packet["status"] == "READY"
    assert "normative_snapshot_status" not in result
    assert "normative_graph_status" not in result["graph_binding"]
    assert "normative_graph_status" not in packet
    assert all(
        "normative_graph_status" not in issue_packet
        and "CONTENT_QUERY_SCOPED_NOT_NORMATIVE" not in issue_packet["warnings"]
        for issue_packet in packet["issue_packets"]
    )
    assert packet["selected_paths"]
    assert any(path["steps"] for path in packet["issue_packets"][0]["paths"])
    assert result["selection"]["token_count"] <= 4096
    assert (
        packet["query_eligibility_context"]["logical_units_sha256"]
        == full_pipeline[1].manifest["logical_units_sha256"]
    )
    assert len(result["generator_context"]["evidence"]) == 3
    assert any(node["origin"] == "EXPANSION" for node in packet["selected_evidence"])


def test_full_c1_provenance_walk_does_not_spend_evidence_budgets(
    full_pipeline, monkeypatch, tmp_path
):
    pipeline, graph, units_path, rows, versions = full_pipeline
    source = versions[0]
    source_id = source["source_entity_id"]
    proof = source["source_content_verification"]
    artifact_id = proof["artifact_id"]
    artifact_key = ("SOURCE_ARTIFACT", artifact_id)
    source_key = ("PROVISION_VERSION", source_id)
    assertion_id = "edge:000-asserted-by"
    assertion = {
        "edge_id": assertion_id,
        "edge_type": "ASSERTED_BY",
        "source_entity_type": source_key[0],
        "source_entity_id": source_key[1],
        "target_entity_type": artifact_key[0],
        "target_entity_id": artifact_key[1],
        "snapshot_id": graph.manifest["graph_snapshot_id"],
        "artifact_id": artifact_id,
        "artifact_locator": proof["source_locator"],
        "source_content_hash": proof["source_content_sha256"],
        "source_content_verification": deepcopy(proof),
        "source_version_binding_status": "BOUND",
        "source_version_id": source_id,
        "source_span_start": 0,
        "source_span_end": len(source["text_raw"]),
        "source_span_text": source["text_raw"],
    }
    targets = versions[1:]
    target_ids = {unit["source_entity_id"] for unit in targets}
    source_references = {
        edge_id: edge
        for edge_id, edge in graph.edges.items()
        if edge.get("edge_type") == "REFERENCES" and edge.get("source_entity_id") == source_id
    }
    nodes = dict(graph.nodes)
    edges = {
        edge_id: edge for edge_id, edge in graph.edges.items() if edge_id not in source_references
    }
    edges[assertion_id] = assertion
    stage_root = (tmp_path / "reconstruction").resolve()
    versions_path = str((stage_root / "provision_versions.jsonl").resolve())
    mapping_sha256 = "d" * 64
    for target in targets:
        target_id = target["source_entity_id"]
        identity_id = f"identity:{target_id}"
        identity_key = ("PROVISION_IDENTITY", identity_id)
        target_key = ("PROVISION_VERSION", target_id)
        nodes[identity_key] = {
            "entity_type": identity_key[0],
            "entity_id": identity_key[1],
            "provision_id": identity_id,
            "snapshot_id": graph.manifest["graph_snapshot_id"],
        }
        nodes[target_key] = {**graph.nodes[target_key], "provision_id": identity_id}
        original = next(
            edge for edge in source_references.values() if edge["target_entity_id"] == target_id
        )
        reference = {
            **original,
            "edge_id": f"reference-identity-{target_id}",
            "target_entity_type": identity_key[0],
            "target_entity_id": identity_key[1],
        }
        edges[reference["edge_id"]] = reference
        version_edge_id = f"edge:100-has-version-{target_id}"
        edges[version_edge_id] = {
            "edge_id": version_edge_id,
            "edge_type": "HAS_VERSION",
            "source_entity_type": identity_key[0],
            "source_entity_id": identity_key[1],
            "target_entity_type": target_key[0],
            "target_entity_id": target_key[1],
            "snapshot_id": graph.manifest["graph_snapshot_id"],
            "verification_status": "SOURCE_BOUND_STRUCTURAL",
            "verification_basis": "SOURCE_BOUND_STRUCTURE",
            "source_version_binding_status": "BOUND",
            "source_structure_binding": {
                "version_mapping_stage": "reconstruction",
                "version_mapping_sha256": mapping_sha256,
                "provision_id": identity_id,
                "version_id": target_id,
            },
        }
    outgoing_rows = {}
    incoming_rows = {}
    for edge in edges.values():
        source_endpoint = (edge["source_entity_type"], edge["source_entity_id"])
        target_endpoint = (edge["target_entity_type"], edge["target_entity_id"])
        outgoing_rows.setdefault(source_endpoint, []).append(edge["edge_id"])
        incoming_rows.setdefault(target_endpoint, []).append(edge["edge_id"])
    manifest = {
        **graph.manifest,
        "stage_paths": {"reconstruction": str(stage_root)},
        "input_hashes": {versions_path: mapping_sha256},
    }
    graph_with_provenance = GraphStore(
        manifest,
        nodes,
        edges,
        {key: tuple(sorted(value)) for key, value in outgoing_rows.items()},
        {key: tuple(sorted(value)) for key, value in incoming_rows.items()},
    )
    monkeypatch.setattr(GraphStore, "load", lambda *_args, **_options: graph_with_provenance)
    pipeline.graph_config.update(
        expansion_candidate_budget=3,
        expansion_node_budget=3,
        max_paths=2,
    )

    result = _retrieve((pipeline, graph_with_provenance, units_path, rows, versions))

    packet = result["evidence_packet"]["issue_packets"][0]
    expected_targets = target_ids
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert expected_targets <= {row["entity_id"] for row in packet["candidate_refs"]}
    assert all(
        row["entity_type"] not in {"SOURCE_ARTIFACT", "PROVISION_IDENTITY", "DOCUMENT"}
        for row in packet["candidate_refs"]
    )
    assert packet["budget"]["candidate_count"] == 3
    assert packet["budget"]["path_count"] == 2
    work = packet["budget"]["work_budget"]
    assert work["end"]["nodes_examined"] <= work["max_nodes_examined"]
    assert work["end"]["edges_examined"] <= work["max_edges_examined"]
    assert {path["node_refs"][-1]["entity_id"] for path in packet["paths"]} == expected_targets
    assert all(
        path["node_refs"][-2]["entity_type"] == "PROVISION_IDENTITY" for path in packet["paths"]
    )
    assert any(
        row.get("edge_id") == assertion_id and row.get("path_retained") is False
        for row in packet["diagnostics"]
    )


@pytest.mark.parametrize("legacy_status", [None, "READY", "NOT_CERTIFIED"])
def test_graph_rechecks_false_and_unknown_endpoints(full_pipeline, legacy_status):
    if legacy_status is not None:
        full_pipeline[1].manifest["normative_graph_status"] = legacy_status
    result = _retrieve(full_pipeline, ("TRUE", "FALSE", "UNKNOWN"))
    assert len(result["reranked_candidates"]) == 1
    assert len(result["generator_context"]["evidence"]) == 1
    issue_packet = result["evidence_packet"]["issue_packets"][0]
    assert all(not path["steps"] for path in issue_packet["paths"])


def test_whole_article_coverage_excludes_false_children_but_keeps_unknown_blocked(full_pipeline):
    not_applicable = _retrieve(full_pipeline, ("TRUE", "FALSE", "FALSE"))
    assert not_applicable["status"] == "RETRIEVAL_COMPLETE"
    assert len(not_applicable["generator_context"]["evidence"]) == 1
    unknown = _retrieve(full_pipeline, ("TRUE", "FALSE", "UNKNOWN"))
    assert unknown["status"] == "INSUFFICIENT_EVIDENCE"
    assert unknown["selection"]["reason_code"] == "MISSING_REFERENCED_EVIDENCE"


def test_full_c1_rejects_graph_with_other_logical_units(full_pipeline):
    full_pipeline[1].manifest["logical_units_sha256"] = "0" * 64
    with pytest.raises(C1PipelineError, match="logical units"):
        _retrieve(full_pipeline)


def test_full_c1_rejects_tampered_source_span(full_pipeline):
    for edge in full_pipeline[1].edges.values():
        edge["source_span_text"] = "Sai nguồn"
    result = _retrieve(full_pipeline)
    assert len(result["reranked_candidates"]) == 1
    assert len(result["generator_context"]["evidence"]) == 1


def test_full_c1_hands_valid_packet_to_generation_and_verification(full_pipeline):
    result = _retrieve(full_pipeline, qa=True)
    assert result["response"]["status"] == "ANSWERED", result
    assert result["response"]["citations"]
    assert result["response"]["evidence_path"]


@pytest.mark.parametrize(
    "time_options",
    [
        {"legal_as_of": "2025-01-01"},
        {
            "query_time_context": {
                "lookup_date": "2025-01-01",
                "basis": "AS_OF_PUBLICATION_SCENARIO",
                "source_url": "https://example.com/question",
                "source_sha256": "a" * 64,
            }
        },
    ],
)
def test_full_c1_accepts_plain_question_without_manual_query_receipt(full_pipeline, time_options):
    result = full_pipeline[0].retrieve(
        "Khi nào được chấm dứt hợp đồng lao động?", mode="full", **time_options
    )
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["applicability"]["source"] == "AUTO_ORDINARY"
    assert result["query_plan"]["explicit_provision_refs"] == []
    assert result["evidence_packet"]["status"] == "READY"
    assert any(
        node["origin"] == "EXPANSION" for node in result["evidence_packet"]["selected_evidence"]
    )


def test_full_c1_selects_discovery_only_expansion_without_emitting_evidence_path(full_pipeline):
    pipeline, graph, _units_path, _rows, versions = full_pipeline
    target_unit = pipeline.units_by_id[versions[1]["unit_id"]]
    distinct_text = "Ngừng hợp đồng lao động khác với quy định của seed."
    target_unit["text_raw"] = distinct_text
    target_unit["retrieval_text"] = f"{target_unit['context_header']}\n[TEXT] {distinct_text}"
    target_unit["content_hash"] = hashlib.sha256(
        target_unit["retrieval_text"].encode("utf-8")
    ).hexdigest()
    version_hash = hashlib.sha256(distinct_text.encode("utf-8")).hexdigest()
    target_unit["source_content_verification"]["version_content_sha256"] = version_hash
    target_node = graph.nodes[("PROVISION_VERSION", versions[1]["source_entity_id"])]
    target_node["text_raw"] = distinct_text
    target_node["content_hash"] = version_hash
    target_node["retrieval_content_hash"] = target_unit["content_hash"]
    target_node["source_content_verification"]["version_content_sha256"] = version_hash
    for edge in graph.edges.values():
        if edge["edge_type"] == "REFERENCES":
            edge["end_bound_state"] = "UNKNOWN"
            edge["valid_to"] = None
    result = pipeline.retrieve(
        "Khi nào được chấm dứt hợp đồng lao động?", mode="full", legal_as_of="2025-01-01"
    )
    assert result["status"] == "RETRIEVAL_COMPLETE"
    assert result["evidence_packet"]["status"] == "READY"
    expansion_nodes = [
        node
        for node in result["evidence_packet"]["selected_evidence"]
        if node["origin"] == "EXPANSION"
    ]
    assert expansion_nodes
    assert all(node.get("discovery_only") is True for node in expansion_nodes)
    assert result["generator_context"]["evidence_path"] == []
    assert result["evidence_packet"]["selected_paths"] == []


def test_full_c1_after_snapshot_graph_error_stub_initializes_discovery_paths(
    full_pipeline, monkeypatch
):
    pipeline, _graph, _units_path, _rows, _versions = full_pipeline

    def raise_after_snapshot(*_args, **_kwargs):
        raise GraphInputError("AFTER_SNAPSHOT", "vượt snapshot trong lúc duyệt graph")

    monkeypatch.setattr(c1_pipeline, "expand_from_seeds", raise_after_snapshot)
    result = pipeline.retrieve(
        "Khi nào được chấm dứt hợp đồng lao động?", mode="full", legal_as_of="2025-01-01"
    )
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert result["reason_code"] == "AFTER_SNAPSHOT"
    assert result["evidence_packet"]["issue_packets"] == [
        {
            "issue_id": "issue-1",
            "status": "UNSUPPORTED",
            "reason_code": "AFTER_SNAPSHOT",
            "evidence_nodes": [],
            "paths": [],
            "discovery_paths": [],
        }
    ]


def test_replay_post_rrf_matches_full_retrieve_and_supports_two_phase_rerank(
    full_pipeline, monkeypatch
):
    pipeline, _graph, units_path, rows, versions = full_pipeline
    question = "Điều 10 Nghị định 45/2013/NĐ-CP quy định gì?"
    plan = compile_query(question, legal_as_of="2025-01-01")
    issue_id = plan["issues"][0]["issue_id"]
    _plan, receipt = fixtures._decision_envelope(
        pipeline,
        question,
        units_path,
        rows,
        [(issue_id, unit["source_entity_id"], "TRUE") for unit in versions],
        legal_as_of="2025-01-01",
    )
    full_result = pipeline.retrieve(
        question, mode="full", legal_as_of="2025-01-01", applicability_decisions=receipt
    )
    fused_top = [
        {
            "unit_id": item["unit_id"],
            "source_entity_id": item["source_entity_id"],
            "row_id": item["row_id"],
            "score": item["score"],
            "rank": item["rank"],
        }
        for item in full_result["fused_candidates"]
    ]

    def fail_reranker(*_args, **_kwargs):
        raise AssertionError("không được khởi tạo hoặc gọi reranker khi tách pha")

    original_reranker = pipeline.reranker
    monkeypatch.setattr(c1_pipeline, "B0Reranker", fail_reranker)
    try:
        pipeline.reranker = None
        prepared = pipeline.prepare_post_rrf(
            question,
            fused_top,
            mode="full",
            legal_as_of="2025-01-01",
            applicability_decisions=receipt,
        )
        assert prepared["early_response"] is None
        expected_windows = [
            {
                "unit_id": row["unit_id"],
                "source_entity_id": row["source_entity_id"],
                "text": row["retrieval_text"],
            }
            for row in full_result["reranked_candidates"]
        ]
        assert sorted(prepared["windows"], key=lambda row: row["unit_id"]) == sorted(
            expected_windows, key=lambda row: row["unit_id"]
        )

        scores = {
            row["unit_id"]: row["reranker_score"] for row in full_result["reranked_candidates"]
        }
        replayed = pipeline.finish_post_rrf(
            question,
            prepared,
            mode="full",
            reranked_scores_by_unit_id=scores,
        )
    finally:
        pipeline.reranker = original_reranker

    for field in ("status", "reason_code", "end_stage", "stages", "query_plan", "eligibility"):
        assert replayed.get(field) == full_result.get(field)
    assert replayed["selection"] == full_result["selection"]
    assert replayed["generator_context"] == full_result["generator_context"]
    assert (
        replayed["evidence_packet"]["selected_evidence"]
        == (full_result["evidence_packet"]["selected_evidence"])
    )
    assert (
        replayed["evidence_packet"]["selected_paths"]
        == (full_result["evidence_packet"]["selected_paths"])
    )
    assert [
        {k: v for k, v in row.items() if k != "channel_hits"}
        for row in replayed["reranked_candidates"]
    ] == [
        {k: v for k, v in row.items() if k != "channel_hits"}
        for row in full_result["reranked_candidates"]
    ]


def test_replay_post_rrf_rejects_mismatched_or_ineligible_fused_top(full_pipeline):
    pipeline = full_pipeline[0]
    full_result = pipeline.retrieve(
        "Khi nào được chấm dứt hợp đồng lao động?", mode="full", legal_as_of="2025-01-01"
    )
    fused_top = [
        {
            "unit_id": item["unit_id"],
            "source_entity_id": item["source_entity_id"],
            "row_id": item["row_id"],
            "score": item["score"],
            "rank": item["rank"],
        }
        for item in full_result["fused_candidates"]
    ]
    bad = deepcopy(fused_top)
    bad[0]["row_id"] = 999999
    with pytest.raises(C1PipelineError):
        pipeline.prepare_post_rrf(
            "Khi nào được chấm dứt hợp đồng lao động?",
            bad,
            mode="full",
            legal_as_of="2025-01-01",
        )

    prepared = pipeline.prepare_post_rrf(
        "Khi nào được chấm dứt hợp đồng lao động?",
        fused_top,
        mode="full",
        legal_as_of="2025-01-01",
    )
    with pytest.raises(C1PipelineError, match="rerank"):
        pipeline.finish_post_rrf(
            "Khi nào được chấm dứt hợp đồng lao động?",
            prepared,
            mode="full",
            reranked_scores_by_unit_id={},
        )
