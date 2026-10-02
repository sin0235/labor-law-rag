import hashlib
from dataclasses import replace
from types import MappingProxyType

from labor_law_rag.retrieval.evidence import _unit_node, build_packet
from labor_law_rag.retrieval.graph import (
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

    old_scope, old_issue = _content_query_scope(query, graph, context, "old-date")
    new_scope, new_issue = _content_query_scope(query, graph, context, "new-date")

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
