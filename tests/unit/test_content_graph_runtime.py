import copy
import hashlib
from dataclasses import replace
from types import MappingProxyType

import pytest

import labor_law_rag.retrieval.graph as graph_runtime
from labor_law_rag.retrieval.evidence import _unit_node, build_packet, validate_packet
from labor_law_rag.retrieval.graph import (
    GraphInputError,
    GraphStore,
    QueryEligibilityContext,
    _content_query_scope,
    _content_unit_reason,
    expand_from_seeds,
    runtime_gate,
    traversal_policy,
)
from labor_law_rag.temporal.eligibility import query_plan_sha256


def _history_fixture():
    nodes = {}
    context_proofs = {}
    for entity_id, artifact_id, source_text, segment in (
        (
            "version-a",
            "artifact-a",
            "Quy định A",
            {"start_inclusive": "2020-01-01", "end_exclusive": "2023-01-01"},
        ),
        (
            "version-b",
            "artifact-b",
            "Quy định B",
            {"start_inclusive": "2021-01-01", "end_exclusive": "2024-01-01"},
        ),
    ):
        artifact_sha = hashlib.sha256(artifact_id.encode()).hexdigest()
        content_sha = hashlib.sha256(source_text.encode()).hexdigest()
        source_sha = hashlib.sha256((source_text + " official").encode()).hexdigest()
        proof = {
            "status": "SOURCE_CONTENT_VERIFIED",
            "artifact_id": artifact_id,
            "artifact_sha256": artifact_sha,
            "source_content_sha256": source_sha,
            "version_content_sha256": content_sha,
            "source_locator": f"$.provisions.{entity_id}",
            "source_element_indexes": [0],
            "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
        }
        context_proofs[entity_id] = {
            key: proof[key]
            for key in (
                "status",
                "artifact_id",
                "artifact_sha256",
                "source_content_sha256",
                "version_content_sha256",
                "source_locator",
                "verification_basis",
            )
        }
        nodes[("SOURCE_ARTIFACT", artifact_id)] = {
            "entity_type": "SOURCE_ARTIFACT",
            "entity_id": artifact_id,
            "sha256": artifact_sha,
        }
        nodes[("PROVISION_VERSION", entity_id)] = {
            "entity_type": "PROVISION_VERSION",
            "entity_id": entity_id,
            "verification_status": "CANDIDATE",
            "content_hash": content_sha,
            "text_raw": source_text,
            "artifact_id": artifact_id,
            "artifact_locator": proof["source_locator"],
            "source_content_hash": source_sha,
            "source_content_verification": proof,
        }

    source_text = nodes[("PROVISION_VERSION", "version-a")]["text_raw"]
    proof = nodes[("PROVISION_VERSION", "version-a")]["source_content_verification"]
    edge = {
        "edge_id": "edge:reference-a-b",
        "edge_type": "REFERENCES",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": "version-a",
        "target_entity_type": "PROVISION_VERSION",
        "target_entity_id": "version-b",
        "snapshot_id": "snapshot_2026-09-04",
        "verification_status": "VERIFIED",
        "normative_graph_eligible": False,
        "source_version_binding_status": "BOUND",
        "source_version_id": "version-a",
        "artifact_id": proof["artifact_id"],
        "artifact_locator": proof["source_locator"],
        "source_content_hash": proof["source_content_sha256"],
        "source_content_verification": proof,
        "source_span_start": 0,
        "source_span_end": len(source_text),
        "source_span_text": source_text,
        "reference_text": source_text,
        "reference_kind": "LEGAL_REFERENCE",
        "valid_from": "2022-01-01",
        "valid_to": "2023-06-01",
        "start_bound_state": "KNOWN",
        "end_bound_state": "KNOWN",
    }
    graph = GraphStore(
        manifest={
            "graph_role": "CONTENT_QUERY_SCOPED",
            "graph_snapshot_id": "snapshot_2026-09-04",
            "snapshot_cutoff": "2026-09-04",
            "logical_units_sha256": "c" * 64,
            "normative_graph_status": "NOT_CERTIFIED",
        },
        nodes=nodes,
        edges={edge["edge_id"]: edge},
        outgoing={("PROVISION_VERSION", "version-a"): (edge["edge_id"],)},
        incoming={("PROVISION_VERSION", "version-b"): (edge["edge_id"],)},
    )
    context = QueryEligibilityContext(
        query_plan_sha256="b" * 64,
        logical_units_sha256="c" * 64,
        snapshot_cutoff="2026-09-04",
        receipt_sha256="d" * 64,
        eligible_entity_ids_by_issue=MappingProxyType(
            {"history-1": frozenset({"version-a", "version-b"})}
        ),
        decision_status_by_issue_entity=MappingProxyType(
            {("history-1", "version-a"): "TRUE", ("history-1", "version-b"): "TRUE"}
        ),
        reviewed_coverage_by_issue_entity=MappingProxyType({}),
        applicable_segments_by_issue_entity=MappingProxyType(
            {
                ("history-1", "version-a"): (segment_a,),
                ("history-1", "version-b"): (segment_b,),
            }
        ),
        source_proof_by_entity=MappingProxyType(context_proofs),
    )
    query = {
        "intent": "CHANGE_HISTORY",
        "_content_query_scoped": True,
        "legal_as_of": None,
        "legal_interval": {"start": "2020-01-01", "end": "2024-01-01"},
        "snapshot_cutoff": "2026-09-04",
        "issues": [
            {
                "issue_id": "history-1",
                "time_basis": "LEGAL_INTERVAL:2020-01-01..2024-01-01 (request)",
                "legal_interval": {"start": "2020-01-01", "end": "2024-01-01"},
                "evidence_role": "DIRECT_RULE",
            }
        ],
        "required_evidence_roles": ["DIRECT_RULE"],
    }
    return graph, context, query, edge


def _content_unit(graph, entity_id):
    node = graph.nodes[("PROVISION_VERSION", entity_id)]
    proof = node["source_content_verification"]
    raw_text = node["text_raw"]
    retrieval_text = f"[TEXT] {raw_text}"
    retrieval_hash = hashlib.sha256(retrieval_text.encode()).hexdigest()
    node["retrieval_content_hash"] = retrieval_hash
    return {
        "unit_id": f"unit:{entity_id}",
        "unit_type": "PROVISION_VERSION",
        "snapshot_cutoff": "2026-09-04",
        "source_entity_type": "PROVISION_VERSION",
        "source_entity_id": entity_id,
        "verification_status": "VERIFIED",
        "text_raw": raw_text,
        "retrieval_text": retrieval_text,
        "content_hash": retrieval_hash,
        "source_content_verification": proof,
        "provenance": {
            "artifact_id": proof["artifact_id"],
            "artifact_sha256": proof["artifact_sha256"],
            "source_locator": proof["source_locator"],
            "source_content_hash": proof["source_content_sha256"],
        },
    }


segment_a = {"start_inclusive": "2020-01-01", "end_exclusive": "2023-01-01"}
segment_b = {"start_inclusive": "2021-01-01", "end_exclusive": "2024-01-01"}


def test_verified_semantic_edge_requires_a_common_history_interval():
    graph, context, query, edge = _history_fixture()

    assert (
        runtime_gate(
            edge,
            graph,
            query,
            eligibility_context=context,
            issue_id="history-1",
            history_window=("2020-01-01", "2024-01-02"),
        )
        is None
    )

    edge["valid_from"] = "2023-02-01"
    assert (
        runtime_gate(
            edge,
            graph,
            query,
            eligibility_context=context,
            issue_id="history-1",
            history_window=("2020-01-01", "2024-01-02"),
        )
        == "NO_COMMON_TEMPORAL_INTERSECTION"
    )


def test_history_expansion_records_common_interval_for_verified_path():
    graph, context, query, _ = _history_fixture()
    query["required_evidence_roles"] = ["DIRECT_RULE", "CONDITION_EXCEPTION"]
    query["issues"][0]["required_evidence_roles"] = ["DIRECT_RULE", "CONDITION_EXCEPTION"]
    target = graph.nodes[("PROVISION_VERSION", "version-b")]
    target_text = "Điều kiện được hưởng gồm các trường hợp sau."
    target["text_raw"] = target_text
    target["content_hash"] = hashlib.sha256(target_text.encode()).hexdigest()
    target["source_content_verification"]["version_content_sha256"] = target["content_hash"]
    source_proofs = dict(context.source_proof_by_entity)
    source_proofs["version-b"] = {
        **source_proofs["version-b"],
        "version_content_sha256": target["content_hash"],
    }
    eligible_ids = {"version-a", "version-b"}
    statuses = {
        ("history-1", "version-a"): "TRUE",
        ("history-1", "version-b"): "TRUE",
    }
    segments = {
        ("history-1", "version-a"): (segment_a,),
        ("history-1", "version-b"): (segment_b,),
    }
    context = replace(
        context,
        query_plan_sha256=query_plan_sha256(query),
        eligible_entity_ids_by_issue=MappingProxyType({"history-1": frozenset(eligible_ids)}),
        decision_status_by_issue_entity=MappingProxyType(statuses),
        applicable_segments_by_issue_entity=MappingProxyType(segments),
        source_proof_by_entity=MappingProxyType(source_proofs),
    )
    units = {
        "unit:version-a": _content_unit(graph, "version-a"),
        "unit:version-b": _content_unit(graph, "version-b"),
    }
    seeds = [
        {
            "rank": 1,
            "source_entity_type": "PROVISION_VERSION",
            "source_entity_id": "version-a",
            "unit_ids": ["unit:version-a"],
        }
    ]
    for index in range(99):
        entity_id = f"seed-{index:03}"
        artifact_id = f"artifact-{entity_id}"
        raw_text = f"Nội dung nguồn {index}."
        content_hash = hashlib.sha256(raw_text.encode()).hexdigest()
        artifact_hash = hashlib.sha256(artifact_id.encode()).hexdigest()
        locator = f"$.provisions.{entity_id}"
        source_hash = hashlib.sha256((raw_text + " official").encode()).hexdigest()
        proof = {
            "status": "SOURCE_CONTENT_VERIFIED",
            "artifact_id": artifact_id,
            "artifact_sha256": artifact_hash,
            "source_content_sha256": source_hash,
            "version_content_sha256": content_hash,
            "source_locator": locator,
            "source_element_indexes": [0],
            "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
        }
        graph.nodes[("SOURCE_ARTIFACT", artifact_id)] = {
            "entity_type": "SOURCE_ARTIFACT",
            "entity_id": artifact_id,
            "sha256": artifact_hash,
        }
        graph.nodes[("PROVISION_VERSION", entity_id)] = {
            "entity_type": "PROVISION_VERSION",
            "entity_id": entity_id,
            "verification_status": "CANDIDATE",
            "content_hash": content_hash,
            "text_raw": raw_text,
            "artifact_id": artifact_id,
            "artifact_locator": locator,
            "source_content_hash": source_hash,
            "source_content_verification": proof,
        }
        source_proofs[entity_id] = {
            key: proof[key]
            for key in (
                "status",
                "artifact_id",
                "artifact_sha256",
                "source_content_sha256",
                "version_content_sha256",
                "source_locator",
                "verification_basis",
            )
        }
        eligible_ids.add(entity_id)
        statuses[("history-1", entity_id)] = "TRUE"
        segments[("history-1", entity_id)] = (segment_a,)
        unit_id = f"unit:{entity_id}"
        units[unit_id] = _content_unit(graph, entity_id)
        seeds.append(
            {
                "rank": index + 2,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": entity_id,
                "unit_ids": [unit_id],
            }
        )
    context = replace(
        context,
        eligible_entity_ids_by_issue=MappingProxyType({"history-1": frozenset(eligible_ids)}),
        decision_status_by_issue_entity=MappingProxyType(statuses),
        applicable_segments_by_issue_entity=MappingProxyType(segments),
        source_proof_by_entity=MappingProxyType(source_proofs),
    )
    expansion = expand_from_seeds(
        graph,
        units,
        query,
        seeds,
        {
            "max_hops": 1,
            "max_nodes": 100,
            "candidate_budget": 100,
            "expansion_candidate_budget": 200,
            "expansion_node_budget": 200,
            "max_paths": 20,
            "max_physical_steps": 4,
        },
        eligibility_context=context,
        issue_id="history-1",
    )

    assert expansion["status"] == "OK"
    assert expansion["budget"]["candidate_count"] == 101
    assert any(
        path["applicable_interval"]
        == {"start_inclusive": "2022-01-01", "end_exclusive": "2023-01-01"}
        for path in expansion["paths"]
    )
    packet = build_packet(
        graph,
        units,
        query,
        expansion,
        eligibility_context=context,
        issue_id="history-1",
    )
    target_evidence = next(
        row for row in packet["evidence_nodes"] if row["source_entity_id"] == "version-b"
    )
    assert packet["status"] == "READY"
    assert target_evidence["applicable_segments"] == [
        {
            "issue_id": "history-1",
            "start_inclusive": "2021-01-01",
            "end_exclusive": "2024-01-01",
        }
    ]


def test_history_semantic_endpoint_unknown_applicability_is_rejected():
    graph, context, query, edge = _history_fixture()
    context = replace(
        context,
        eligible_entity_ids_by_issue=MappingProxyType({"history-1": frozenset({"version-a"})}),
        decision_status_by_issue_entity=MappingProxyType(
            {("history-1", "version-a"): "TRUE", ("history-1", "version-b"): "UNKNOWN"}
        ),
    )

    assert (
        runtime_gate(
            edge,
            graph,
            query,
            eligibility_context=context,
            issue_id="history-1",
            history_window=("2020-01-01", "2024-01-02"),
        )
        == "UNKNOWN_APPLICABILITY"
    )


def test_content_unit_binds_raw_and_retrieval_text_hashes_separately():
    graph, context, _, _ = _history_fixture()
    unit = _content_unit(graph, "version-a")

    assert _content_unit_reason(unit, graph, context, "history-1") is None

    unit["retrieval_text"] += " altered"
    assert _content_unit_reason(unit, graph, context, "history-1") == "UNIT_CONTENT_HASH_MISMATCH"


def test_content_issue_binding_is_independent_of_evidence_role():
    graph, _, _, _ = _history_fixture()
    unit = _content_unit(graph, "version-a")
    query = {
        "_content_query_scoped": True,
        "issues": [{"issue_id": "history-1", "evidence_role": "DIRECT_RULE"}],
    }
    for roles in ([], ["CONDITION_EXCEPTION"]):
        candidate = {"roles": roles, "origin": "SEED", "seed_id": "version-a"}
        node = _unit_node(unit, candidate, query, "snapshot-test")
        assert node["issue_ids"] == ["history-1"]
        assert node["roles"] == roles
    query.pop("_content_query_scoped")
    assert _unit_node(unit, candidate, query, "snapshot-test")["issue_ids"] == []


def test_point_date_eligibility_is_rechecked_per_issue():
    graph, context, query, _ = _history_fixture()
    query["intent"] = "LEGAL_STATE"
    query["issues"] = [
        {
            "issue_id": "old-date",
            "time_basis": "LEGAL_AS_OF:2021-01-01 (request)",
            "legal_as_of": "2021-01-01",
            "legal_interval": None,
            "evidence_role": "DIRECT_RULE",
        },
        {
            "issue_id": "new-date",
            "time_basis": "LEGAL_AS_OF:2023-01-01 (request)",
            "legal_as_of": "2023-01-01",
            "legal_interval": None,
            "evidence_role": "DIRECT_RULE",
        },
    ]
    context = replace(
        context,
        query_plan_sha256=query_plan_sha256(query),
        eligible_entity_ids_by_issue=MappingProxyType(
            {
                "old-date": frozenset({"version-a"}),
                "new-date": frozenset({"version-b"}),
            }
        ),
        decision_status_by_issue_entity=MappingProxyType(
            {
                ("old-date", "version-a"): "TRUE",
                ("old-date", "version-b"): "FALSE",
                ("new-date", "version-a"): "FALSE",
                ("new-date", "version-b"): "TRUE",
            }
        ),
    )
    old_a = _content_unit(graph, "version-a")
    old_b = _content_unit(graph, "version-b")
    new_a = _content_unit(graph, "version-a")
    new_b = _content_unit(graph, "version-b")

    old_pair = _content_query_scope(query, graph, context, "old-date")
    new_pair = _content_query_scope(query, graph, context, "new-date")
    assert old_pair is not None and new_pair is not None
    old_scope, old_issue = old_pair
    new_scope, new_issue = new_pair

    assert old_scope["legal_as_of"] == old_issue["legal_as_of"] == "2021-01-01"
    assert new_scope["legal_as_of"] == new_issue["legal_as_of"] == "2023-01-01"
    assert _content_unit_reason(old_a, graph, context, "old-date") is None
    assert _content_unit_reason(old_b, graph, context, "old-date") == "INELIGIBLE_ENDPOINT"
    assert _content_unit_reason(new_a, graph, context, "new-date") == "INELIGIBLE_ENDPOINT"
    assert _content_unit_reason(new_b, graph, context, "new-date") is None


def test_content_role_mapping_survives_expansion_and_packet_replay():
    for edge_type, role, target_text, edge_fields in (
        (
            "DETAILS_OR_GUIDES",
            "DETAIL_GUIDANCE",
            "Nội dung này được hướng dẫn thi hành theo văn bản liên quan.",
            {"guidance_role": "IMPLEMENTATION"},
        ),
        (
            "DEFINES_OR_EXPLAINS",
            "DEFINITION_SCOPE",
            "Thuật ngữ này được hiểu là phạm vi quan hệ được quy định.",
            {"defined_term": "thuật ngữ", "definition_scope": "phạm vi quy định"},
        ),
    ):
        graph, context, query, edge = _history_fixture()
        query["required_evidence_roles"] = ["DIRECT_RULE", role]
        query["issues"][0]["required_evidence_roles"] = ["DIRECT_RULE", role]
        target = graph.nodes[("PROVISION_VERSION", "version-b")]
        target["text_raw"] = target_text
        target["content_hash"] = hashlib.sha256(target_text.encode()).hexdigest()
        target["source_content_verification"]["version_content_sha256"] = target["content_hash"]
        source_proofs = dict(context.source_proof_by_entity)
        source_proofs["version-b"] = {
            **source_proofs["version-b"],
            "version_content_sha256": target["content_hash"],
        }
        context = replace(
            context,
            query_plan_sha256=query_plan_sha256(query),
            source_proof_by_entity=MappingProxyType(source_proofs),
        )
        edge["edge_type"] = edge_type
        edge.update(edge_fields)
        units = {
            "unit:version-a": _content_unit(graph, "version-a"),
            "unit:version-b": _content_unit(graph, "version-b"),
        }
        seeds = [
            {
                "rank": 1,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "version-a",
                "unit_ids": ["unit:version-a"],
            }
        ]
        expansion = expand_from_seeds(
            graph,
            units,
            query,
            seeds,
            {"max_hops": 1, "max_nodes": 100, "candidate_budget": 100, "max_paths": 20},
            eligibility_context=context,
            issue_id="history-1",
        )

        assert (
            traversal_policy(
                edge,
                {
                    "_content_query_scoped": True,
                    "intent": "CHANGE_HISTORY",
                    "required_evidence_roles": [role],
                },
                "OUTGOING",
            )
            is None
        )
        assert expansion["role_assignments"]["version-b"] == [role]
        assert any(path["steps"][0]["edge_type"] == edge_type for path in expansion["paths"])
        packet = build_packet(
            graph,
            units,
            query,
            expansion,
            eligibility_context=context,
            issue_id="history-1",
        )
        assert packet["status"] == "READY"


def _point_content_fixture(node_specs, edge_specs, *, issue_id="issue-1", legal_as_of="2023-06-01"):
    nodes = {}
    context_proofs = {}
    units = {}
    eligible_ids = set()
    for entity_type, entity_id, text_raw in node_specs:
        if entity_type == "PROVISION_VERSION":
            artifact_id = f"artifact:{entity_id}"
            artifact_sha = hashlib.sha256(artifact_id.encode()).hexdigest()
            content_sha = hashlib.sha256(text_raw.encode()).hexdigest()
            source_sha = hashlib.sha256((text_raw + " official").encode()).hexdigest()
            proof = {
                "status": "SOURCE_CONTENT_VERIFIED",
                "artifact_id": artifact_id,
                "artifact_sha256": artifact_sha,
                "source_content_sha256": source_sha,
                "version_content_sha256": content_sha,
                "source_locator": f"$.provisions.{entity_id}",
                "source_element_indexes": [0],
                "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
            }
            context_proofs[entity_id] = {
                key: proof[key]
                for key in (
                    "status",
                    "artifact_id",
                    "artifact_sha256",
                    "source_content_sha256",
                    "version_content_sha256",
                    "source_locator",
                    "verification_basis",
                )
            }
            nodes[("SOURCE_ARTIFACT", artifact_id)] = {
                "entity_type": "SOURCE_ARTIFACT",
                "entity_id": artifact_id,
                "sha256": artifact_sha,
            }
            nodes[("PROVISION_VERSION", entity_id)] = {
                "entity_type": "PROVISION_VERSION",
                "entity_id": entity_id,
                "verification_status": "CANDIDATE",
                "content_hash": content_sha,
                "text_raw": text_raw,
                "artifact_id": artifact_id,
                "artifact_locator": proof["source_locator"],
                "source_content_hash": source_sha,
                "source_content_verification": proof,
            }
            eligible_ids.add(entity_id)
        else:
            nodes[(entity_type, entity_id)] = {
                "entity_type": entity_type,
                "entity_id": entity_id,
            }

    edges = {}
    outgoing = {}
    incoming = {}
    for spec in edge_specs:
        src_type, src_id = spec["source"]
        tgt_type, tgt_id = spec["target"]
        edge_type = spec["edge_type"]
        edge_id = spec["edge_id"]
        edge = {
            "edge_id": edge_id,
            "edge_type": edge_type,
            "source_entity_type": src_type,
            "source_entity_id": src_id,
            "target_entity_type": tgt_type,
            "target_entity_id": tgt_id,
            "snapshot_id": "snapshot_2026-09-04",
            "verification_status": spec.get("verification_status", "VERIFIED"),
            "normative_graph_eligible": False,
        }
        if edge_type == "REFERENCES":
            src_node = nodes[(src_type, src_id)]
            proof = src_node["source_content_verification"]
            src_text = src_node["text_raw"]
            edge.update(
                {
                    "source_version_binding_status": "BOUND",
                    "source_version_id": src_id,
                    "artifact_id": proof["artifact_id"],
                    "artifact_locator": proof["source_locator"],
                    "source_content_hash": proof["source_content_sha256"],
                    "source_content_verification": proof,
                    "source_span_start": 0,
                    "source_span_end": len(src_text),
                    "source_span_text": src_text,
                    "reference_text": src_text,
                    "reference_kind": "LEGAL_REFERENCE",
                    "valid_from": spec.get("valid_from", "2022-01-01"),
                    "valid_to": spec.get("valid_to", "2024-01-01"),
                    "start_bound_state": spec.get("start_bound_state", "KNOWN"),
                    "end_bound_state": spec.get("end_bound_state", "KNOWN"),
                }
            )
            if "closure_verified_through" in spec:
                edge["closure_verified_through"] = spec["closure_verified_through"]
        else:
            edge["verification_status"] = spec.get("verification_status", "SOURCE_BOUND_STRUCTURAL")
            edge["verification_basis"] = spec.get("verification_basis", "SOURCE_BOUND_STRUCTURE")
            edge["artifact_id"] = None
            edge["artifact_locator"] = None
            edge["source_content_hash"] = None
            edge["source_span_start"] = None
            edge["source_span_end"] = None
            if edge_type == "CONTAINS":
                nodes[(tgt_type, tgt_id)]["document_id"] = src_id
            elif edge_type == "STRUCTURAL_PARENT":
                nodes[(src_type, src_id)]["parent_id"] = tgt_id
                doc_id = nodes[(src_type, src_id)].setdefault("document_id", "doc-1")
                nodes[(tgt_type, tgt_id)].setdefault("document_id", doc_id)
            elif edge_type == "HAS_VERSION":
                nodes[(tgt_type, tgt_id)]["provision_id"] = src_id
        edges[edge_id] = edge
        outgoing.setdefault((src_type, src_id), []).append(edge_id)
        incoming.setdefault((tgt_type, tgt_id), []).append(edge_id)

    graph = GraphStore(
        manifest={
            "graph_role": "CONTENT_QUERY_SCOPED",
            "graph_snapshot_id": "snapshot_2026-09-04",
            "snapshot_cutoff": "2026-09-04",
            "logical_units_sha256": "c" * 64,
            "normative_graph_status": "NOT_CERTIFIED",
        },
        nodes=nodes,
        edges=edges,
        outgoing={key: tuple(value) for key, value in outgoing.items()},
        incoming={key: tuple(value) for key, value in incoming.items()},
    )
    query = {
        "intent": "LEGAL_STATE",
        "_content_query_scoped": True,
        "legal_as_of": legal_as_of,
        "snapshot_cutoff": "2026-09-04",
        "issues": [
            {
                "issue_id": issue_id,
                "time_basis": f"LEGAL_AS_OF:{legal_as_of} (request)",
                "legal_as_of": legal_as_of,
                "evidence_role": "DIRECT_RULE",
                "required_evidence_roles": ["DIRECT_RULE"],
            }
        ],
        "required_evidence_roles": ["DIRECT_RULE"],
    }
    context = QueryEligibilityContext(
        query_plan_sha256=query_plan_sha256(query),
        logical_units_sha256="c" * 64,
        snapshot_cutoff="2026-09-04",
        receipt_sha256="d" * 64,
        eligible_entity_ids_by_issue=MappingProxyType({issue_id: frozenset(eligible_ids)}),
        decision_status_by_issue_entity=MappingProxyType(
            {(issue_id, eid): "TRUE" for eid in eligible_ids}
        ),
        reviewed_coverage_by_issue_entity=MappingProxyType({}),
        applicable_segments_by_issue_entity=MappingProxyType({}),
        source_proof_by_entity=MappingProxyType(context_proofs),
    )
    for entity_id in eligible_ids:
        units[f"unit:{entity_id}"] = _content_unit(graph, entity_id)
    return graph, units, query, context


def test_content_graph_discovers_incoming_contains_and_references(monkeypatch):
    graph, units, query, context = _point_content_fixture(
        [
            ("PROVISION_VERSION", "version-seed", "Khoản seed."),
            ("PROVISION_VERSION", "version-citer", "Điều khác dẫn chiếu về khoản seed."),
        ],
        [
            {
                "edge_id": "edge:ref-in",
                "edge_type": "REFERENCES",
                "source": ("PROVISION_VERSION", "version-citer"),
                "target": ("PROVISION_VERSION", "version-seed"),
            }
        ],
    )
    assert (
        traversal_policy(
            {"edge_id": "e:contains", "edge_type": "CONTAINS"},
            {
                "intent": "LEGAL_STATE",
                "_content_query_scoped": True,
                "required_evidence_roles": ["DIRECT_RULE"],
            },
            "INCOMING",
        )
        is None
    )
    assert (
        traversal_policy(
            {"edge_id": "e:ref", "edge_type": "REFERENCES"},
            {
                "intent": "LEGAL_STATE",
                "_content_query_scoped": True,
                "required_evidence_roles": ["DIRECT_RULE"],
            },
            "INCOMING",
        )
        is None
    )

    expansion = expand_from_seeds(
        graph,
        units,
        query,
        [
            {
                "rank": 1,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "version-seed",
                "unit_ids": ["unit:version-seed"],
            }
        ],
        {"max_hops": 2, "max_nodes": 100, "candidate_budget": 100, "max_paths": 20},
        eligibility_context=context,
        issue_id="issue-1",
    )
    assert len(expansion["paths"]) == 1
    step = expansion["paths"][0]["steps"][0]
    assert step["traversal_direction"] == "INCOMING"
    assert (step["source_entity_id"], step["target_entity_id"]) == (
        "version-citer",
        "version-seed",
    )
    packet = build_packet(
        graph,
        units,
        query,
        expansion,
        eligibility_context=context,
        issue_id="issue-1",
    )
    validate_packet(
        packet,
        graph,
        units,
        eligibility_context=context,
    )

    monkeypatch.setattr(graph_runtime, "_content_structural_proof_ok", lambda *_args: True)
    s_graph, s_units, s_query, s_context = _point_content_fixture(
        [
            ("DOCUMENT", "doc-1", ""),
            ("PROVISION_IDENTITY", "ident-a", ""),
            ("PROVISION_IDENTITY", "ident-b", ""),
            ("PROVISION_VERSION", "version-a", "Khoản A."),
            ("PROVISION_VERSION", "version-b", "Khoản B."),
        ],
        [
            {
                "edge_id": "edge:c-a",
                "edge_type": "CONTAINS",
                "source": ("DOCUMENT", "doc-1"),
                "target": ("PROVISION_IDENTITY", "ident-a"),
            },
            {
                "edge_id": "edge:c-b",
                "edge_type": "CONTAINS",
                "source": ("DOCUMENT", "doc-1"),
                "target": ("PROVISION_IDENTITY", "ident-b"),
            },
            {
                "edge_id": "edge:hv-a",
                "edge_type": "HAS_VERSION",
                "source": ("PROVISION_IDENTITY", "ident-a"),
                "target": ("PROVISION_VERSION", "version-a"),
            },
            {
                "edge_id": "edge:hv-b",
                "edge_type": "HAS_VERSION",
                "source": ("PROVISION_IDENTITY", "ident-b"),
                "target": ("PROVISION_VERSION", "version-b"),
            },
        ],
    )
    s_exp = expand_from_seeds(
        s_graph,
        s_units,
        s_query,
        [
            {
                "rank": 1,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "version-a",
                "unit_ids": ["unit:version-a"],
            }
        ],
        {
            "max_hops": 2,
            "max_nodes": 100,
            "candidate_budget": 100,
            "max_paths": 20,
            "max_physical_steps": 16,
        },
        eligibility_context=s_context,
        issue_id="issue-1",
    )
    assert len(s_exp["paths"]) == 1
    assert [step["traversal_direction"] for step in s_exp["paths"][0]["steps"]] == [
        "INCOMING",
        "INCOMING",
        "OUTGOING",
        "OUTGOING",
    ]


def test_long_physical_chain_and_path_budget_frontier_survival(monkeypatch):
    monkeypatch.setattr(graph_runtime, "_content_structural_proof_ok", lambda *_args: True)
    node_specs = [
        ("PROVISION_VERSION", "version-seed", "Khoản seed."),
        ("PROVISION_VERSION", "version-near", "Khoản gần chiếm quota proof."),
        ("PROVISION_VERSION", "version-long-mid", "Khoản trung gian không đạt."),
        ("PROVISION_VERSION", "version-long-end", "Khoản cuối chuỗi vật lý dài."),
        *[("PROVISION_IDENTITY", f"ident-{i}", "") for i in range(6)],
    ]
    edge_specs = [
        {
            "edge_id": "edge:01-near",
            "edge_type": "REFERENCES",
            "source": ("PROVISION_VERSION", "version-seed"),
            "target": ("PROVISION_VERSION", "version-near"),
        },
        {
            "edge_id": "edge:02-hv-start",
            "edge_type": "HAS_VERSION",
            "source": ("PROVISION_IDENTITY", "ident-0"),
            "target": ("PROVISION_VERSION", "version-seed"),
        },
        *[
            {
                "edge_id": f"edge:{10 + i}-parent",
                "edge_type": "STRUCTURAL_PARENT",
                "source": ("PROVISION_IDENTITY", f"ident-{i}"),
                "target": ("PROVISION_IDENTITY", f"ident-{i + 1}"),
            }
            for i in range(5)
        ],
        {
            "edge_id": "edge:20-hv-end",
            "edge_type": "HAS_VERSION",
            "source": ("PROVISION_IDENTITY", "ident-5"),
            "target": ("PROVISION_VERSION", "version-long-mid"),
        },
        {
            "edge_id": "edge:21-ref-discovery",
            "edge_type": "REFERENCES",
            "source": ("PROVISION_VERSION", "version-long-mid"),
            "target": ("PROVISION_VERSION", "version-long-end"),
            "end_bound_state": "UNKNOWN",
            "valid_to": None,
        },
    ]
    graph, units, query, context = _point_content_fixture(node_specs, edge_specs)
    expansion = expand_from_seeds(
        graph,
        units,
        query,
        [
            {
                "rank": 1,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "version-seed",
                "unit_ids": ["unit:version-seed"],
            }
        ],
        {
            "policy_version": "c1-full-query-scoped-v3",
            "max_hops": 2,
            "max_nodes": 100,
            "candidate_budget": 100,
            "max_paths": 1,
            "max_physical_steps": 16,
        },
        eligibility_context=context,
        issue_id="issue-1",
    )
    # Branch 1 chiếm đủ max_paths=1 và branch 2 chạm PATH_BUDGET ở version-long-mid,
    # nhưng frontier vẫn đi tiếp >4 bước vật lý tới discovery_paths ở bước thứ 8.
    assert any(row.get("reason_code") == "PATH_BUDGET" for row in expansion["decisions"])
    assert len(expansion["paths"]) == 1
    assert len(expansion["discovery_paths"]) == 1
    assert expansion["discovery_paths"][0]["physical_edge_count"] == 8
    packet = build_packet(
        graph,
        units,
        query,
        expansion,
        eligibility_context=context,
        issue_id="issue-1",
    )
    validate_packet(
        packet,
        graph,
        units,
        eligibility_context=context,
    )


def test_selector_accepts_discovery_target_when_intermediate_exceeds_path_budget(monkeypatch):
    from labor_law_rag.retrieval.c1_evidence import _validated_packets

    original = build_packet

    def check_selector(graph, units, query, expansion, **kwargs):
        packet = original(graph, units, query, expansion, **kwargs)
        nodes, _paths, _unsupported = _validated_packets(query, [{"issue_id": "issue-1", **packet}])
        assert any(node["source_entity_id"] == "version-long-end" for node in nodes.values())
        return packet

    monkeypatch.setattr(
        __import__(__name__, fromlist=["build_packet"]), "build_packet", check_selector
    )
    test_long_physical_chain_and_path_budget_frontier_survival(monkeypatch)


def test_discovery_only_isolation_interval_rejection_promotion_and_seed_protection(monkeypatch):
    # 1. Interval query vẫn chặn UNKNOWN_BOUND (không đưa vào discovery_paths).
    h_graph, h_context, h_query, h_edge = _history_fixture()
    h_context = replace(h_context, query_plan_sha256=query_plan_sha256(h_query))
    h_edge.update({"valid_to": None, "end_bound_state": "UNKNOWN"})
    h_units = {
        "unit:version-a": _content_unit(h_graph, "version-a"),
        "unit:version-b": _content_unit(h_graph, "version-b"),
    }
    h_exp = expand_from_seeds(
        h_graph,
        h_units,
        h_query,
        [
            {
                "rank": 1,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "version-a",
                "unit_ids": ["unit:version-a"],
            }
        ],
        {"max_hops": 2, "max_nodes": 100, "candidate_budget": 100, "max_paths": 20},
        eligibility_context=h_context,
        issue_id="history-1",
    )
    assert h_exp["paths"] == []
    assert h_exp["discovery_paths"] == []

    # 2. Point query đưa UNKNOWN_BOUND vào discovery_paths và bảo vệ seed khỏi eviction.
    monkeypatch.setattr(graph_runtime, "_content_structural_proof_ok", lambda *_args: True)
    graph, units, query, context = _point_content_fixture(
        [
            ("PROVISION_IDENTITY", "ident-1", ""),
            ("PROVISION_IDENTITY", "ident-exc", ""),
            ("PROVISION_VERSION", "seed-1", "Điều 1."),
            ("PROVISION_VERSION", "seed-2", "Điều 2."),
            ("PROVISION_VERSION", "exp-discovery", "Điều 3 được dẫn chiếu không rõ cận trên."),
            ("PROVISION_VERSION", "exp-exception", "Điều 4 trừ trường hợp ngoại lệ."),
        ],
        [
            {
                "edge_id": "edge:01-hv-seed1",
                "edge_type": "HAS_VERSION",
                "source": ("PROVISION_IDENTITY", "ident-1"),
                "target": ("PROVISION_VERSION", "seed-1"),
            },
            {
                "edge_id": "edge:02-sp-exc",
                "edge_type": "STRUCTURAL_PARENT",
                "source": ("PROVISION_IDENTITY", "ident-1"),
                "target": ("PROVISION_IDENTITY", "ident-exc"),
            },
            {
                "edge_id": "edge:03-hv-exc",
                "edge_type": "HAS_VERSION",
                "source": ("PROVISION_IDENTITY", "ident-exc"),
                "target": ("PROVISION_VERSION", "exp-exception"),
            },
            {
                "edge_id": "edge:1-disc",
                "edge_type": "REFERENCES",
                "source": ("PROVISION_VERSION", "seed-2"),
                "target": ("PROVISION_VERSION", "exp-discovery"),
                "end_bound_state": "UNKNOWN",
                "valid_to": None,
            },
        ],
    )
    query["required_evidence_roles"] = ["DIRECT_RULE", "CONDITION_EXCEPTION"]
    query["issues"][0]["required_evidence_roles"] = ["DIRECT_RULE", "CONDITION_EXCEPTION"]
    context = replace(context, query_plan_sha256=query_plan_sha256(query))
    expansion = expand_from_seeds(
        graph,
        units,
        query,
        [
            {
                "rank": 1,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "seed-1",
                "unit_ids": ["unit:seed-1"],
            },
            {
                "rank": 2,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "seed-2",
                "unit_ids": ["unit:seed-2"],
            },
        ],
        {
            "max_hops": 2,
            "max_nodes": 3,
            "candidate_budget": 2,
            "expansion_candidate_budget": 3,
            "expansion_node_budget": 3,
            "max_paths": 20,
            "max_physical_steps": 16,
        },
        eligibility_context=context,
        issue_id="issue-1",
    )
    candidate_by_id = {c["entity_id"]: c for c in expansion["candidates"]}
    assert "seed-2" in candidate_by_id
    assert "exp-exception" not in candidate_by_id
    assert candidate_by_id["exp-discovery"].get("discovery_only") is True
    assert expansion["paths"] == []
    assert len(expansion["discovery_paths"]) == 1
    packet = build_packet(
        graph, units, query, expansion, eligibility_context=context, issue_id="issue-1"
    )
    validate_packet(packet, graph, units, eligibility_context=context)
    disc_node = next(
        n for n in packet["evidence_nodes"] if n["source_entity_id"] == "exp-discovery"
    )
    assert disc_node.get("discovery_only") is True

    bad_node_packet = copy.deepcopy(packet)
    for n in bad_node_packet["evidence_nodes"]:
        if n["source_entity_id"] == "exp-discovery":
            n.pop("discovery_only", None)
    with pytest.raises(GraphInputError, match="EVIDENCE_CANDIDATE_MISMATCH"):
        validate_packet(bad_node_packet, graph, units, eligibility_context=context)

    bad_budget_packet = copy.deepcopy(packet)
    bad_budget_packet["budget"]["discovery_path_count"] = 0
    with pytest.raises(GraphInputError, match="BUDGET_EXCEEDED"):
        validate_packet(bad_budget_packet, graph, units, eligibility_context=context)

    # 3. Promotion: discovery từ seed-2 trước rồi path xác minh từ seed-1 xóa cờ discovery_only.
    seed1_node = graph.nodes[("PROVISION_VERSION", "seed-1")]
    graph.edges["edge:promote"] = {
        **graph.edges["edge:1-disc"],
        "edge_id": "edge:promote",
        "source_entity_id": "seed-1",
        "source_version_id": "seed-1",
        "artifact_id": seed1_node["artifact_id"],
        "artifact_locator": seed1_node["artifact_locator"],
        "source_content_hash": seed1_node["source_content_hash"],
        "source_content_verification": seed1_node["source_content_verification"],
        "source_span_start": 0,
        "source_span_end": len(seed1_node["text_raw"]),
        "source_span_text": seed1_node["text_raw"],
        "reference_text": seed1_node["text_raw"],
        "valid_to": "2024-01-01",
        "end_bound_state": "KNOWN",
    }
    graph.outgoing[("PROVISION_VERSION", "seed-1")] = (
        *graph.outgoing.get(("PROVISION_VERSION", "seed-1"), ()),
        "edge:promote",
    )
    graph.incoming[("PROVISION_VERSION", "exp-discovery")] = (
        *graph.incoming.get(("PROVISION_VERSION", "exp-discovery"), ()),
        "edge:promote",
    )
    promoted_exp = expand_from_seeds(
        graph,
        units,
        query,
        [
            {
                "rank": 1,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "seed-2",
                "unit_ids": ["unit:seed-2"],
            },
            {
                "rank": 2,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "seed-1",
                "unit_ids": ["unit:seed-1"],
            },
        ],
        {"max_hops": 2, "max_nodes": 100, "candidate_budget": 100, "max_paths": 20},
        eligibility_context=context,
        issue_id="issue-1",
    )
    promoted_by_id = {c["entity_id"]: c for c in promoted_exp["candidates"]}
    assert "discovery_only" not in promoted_by_id["exp-discovery"]
    assert any(p["node_refs"][-1]["entity_id"] == "exp-discovery" for p in promoted_exp["paths"])
    promoted_packet = build_packet(
        graph, units, query, promoted_exp, eligibility_context=context, issue_id="issue-1"
    )
    validate_packet(promoted_packet, graph, units, eligibility_context=context)
    promoted_node = next(
        n for n in promoted_packet["evidence_nodes"] if n["source_entity_id"] == "exp-discovery"
    )
    assert "discovery_only" not in promoted_node


def test_discovery_only_edge_cannot_evict_seed_when_candidate_budget_full(monkeypatch):
    monkeypatch.setattr(graph_runtime, "_content_structural_proof_ok", lambda *_args: True)
    graph, units, query, context = _point_content_fixture(
        [
            ("PROVISION_VERSION", "seed-1", "Điều 1."),
            ("PROVISION_VERSION", "seed-2", "Điều 2."),
            (
                "PROVISION_VERSION",
                "exp-disc-role",
                "Điều 3 trừ trường hợp ngoại lệ dẫn chiếu không rõ cận trên.",
            ),
        ],
        [
            {
                "edge_id": "edge:1-disc-evict",
                "edge_type": "REFERENCES",
                "source": ("PROVISION_VERSION", "seed-1"),
                "target": ("PROVISION_VERSION", "exp-disc-role"),
                "end_bound_state": "UNKNOWN",
                "valid_to": None,
            }
        ],
    )
    query["required_evidence_roles"] = ["DIRECT_RULE", "CONDITION_EXCEPTION"]
    query["issues"][0]["required_evidence_roles"] = ["DIRECT_RULE", "CONDITION_EXCEPTION"]
    context = replace(context, query_plan_sha256=query_plan_sha256(query))
    expansion = expand_from_seeds(
        graph,
        units,
        query,
        [
            {
                "rank": 1,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "seed-1",
                "unit_ids": ["unit:seed-1"],
            },
            {
                "rank": 2,
                "source_entity_type": "PROVISION_VERSION",
                "source_entity_id": "seed-2",
                "unit_ids": ["unit:seed-2"],
            },
        ],
        {
            "max_hops": 2,
            "max_nodes": 2,
            "candidate_budget": 2,
            "expansion_candidate_budget": 2,
            "expansion_node_budget": 2,
            "max_paths": 20,
            "max_physical_steps": 16,
        },
        eligibility_context=context,
        issue_id="issue-1",
    )
    assert "CONDITION_EXCEPTION" in expansion["role_assignments"]["exp-disc-role"]
    candidate_ids = {c["entity_id"] for c in expansion["candidates"]}
    assert candidate_ids == {"seed-1", "seed-2"}
    assert expansion["discovery_paths"] == []
    assert any(
        d["stage"] == "TRAVERSAL"
        and d["reason_code"] == "BUDGET_EXCEEDED"
        and d.get("to_entity_id") == "exp-disc-role"
        for d in expansion["decisions"]
    )
    assert not any(d["reason_code"] == "LOW_PRIORITY_SEED_REPLACED" for d in expansion["decisions"])
    packet = build_packet(
        graph, units, query, expansion, eligibility_context=context, issue_id="issue-1"
    )
    validate_packet(packet, graph, units, eligibility_context=context)
