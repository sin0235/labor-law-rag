"""Kiểm tra cạnh ngữ nghĩa từ bằng chứng nguồn và transition đã xác minh."""

import hashlib
import json
from typing import Any, cast

import pytest

import labor_law_rag.retrieval.graph as retrieval_graph
from labor_law_rag.cross_document.domain_relations import _bind_source_version
from labor_law_rag.graph import materialize as graph
from labor_law_rag.retrieval.graph import GraphStore, GraphTraversalBudget


@pytest.mark.parametrize("status", ["UNKNOWN", "CANDIDATE", "CONFLICT", "VERIFIED"])
def test_snapshot_rejects_normative_semantic_edge_without_source_span(status):
    from labor_law_rag.retrieval.snapshot_validation import SnapshotValidationError, validate_graph

    edge = graph._content_edge(
        "REFERENCES",
        "PROVISION_VERSION",
        "version:source",
        "PROVISION_IDENTITY",
        "provision:target",
        snapshot_id="snapshot_2026-09-04",
        verification_status=status,
        normative_graph_eligible=True,
    )
    with pytest.raises(SnapshotValidationError, match="VERIFIED|source span"):
        validate_graph(list(_nodes().values()), [edge], "snapshot_2026-09-04")


def test_snapshot_accepts_verified_span_but_rejects_normative_flag_in_content_graph():
    from labor_law_rag.retrieval.snapshot_validation import SnapshotValidationError, validate_graph

    edge = graph._content_edge(
        "REFERENCES",
        "PROVISION_VERSION",
        "version:source",
        "PROVISION_IDENTITY",
        "provision:target",
        snapshot_id="snapshot_2026-09-04",
        source_span_start=0,
        source_span_end=4,
        normative_graph_eligible=True,
    )
    validate_graph(list(_nodes().values()), [edge], "snapshot_2026-09-04")
    with pytest.raises(SnapshotValidationError, match="content graph"):
        validate_graph(
            list(_nodes().values()),
            [edge],
            "snapshot_2026-09-04",
            graph_role="CONTENT_QUERY_SCOPED",
        )


def _version(text: str = "Sửa đổi Điều 1.") -> dict[str, Any]:
    digest = hashlib.sha256(text.encode()).hexdigest()
    proof = {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": "artifact:1",
        "artifact_sha256": "a" * 64,
        "source_content_sha256": "b" * 64,
        "version_content_sha256": digest,
        "source_locator": "$.data.documentContent.content.html_elements[1]",
        "source_element_indexes": [1, 2],
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }
    return {
        "version_id": "version:source",
        "provision_id": "provision:source",
        "text_normalized": text,
        "content_hash": digest,
        "artifact_id": "artifact:1",
        "artifact_locator": proof["source_locator"],
        "source_content_sha256": "b" * 64,
        "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
        "source_content_verification": proof,
    }


def _unit(version):
    proof = version["source_content_verification"]
    return {
        "source_entity_id": version["version_id"],
        "text_raw": version["text_normalized"],
        "verification_status": version["verification_status"],
        "source_content_verification": proof,
        "provenance": {
            "artifact_id": "artifact:1",
            "artifact_sha256": "a" * 64,
            "source_locator": proof["source_locator"],
            "source_content_hash": "b" * 64,
        },
    }


def _nodes() -> dict[tuple[str, str], dict[str, Any]]:
    return {
        (kind, ident): {
            "entity_type": kind,
            "entity_id": ident,
            "snapshot_id": "snapshot_2026-09-04",
        }
        for kind, ident in [
            ("DOCUMENT", "document:target"),
            ("PROVISION_IDENTITY", "provision:source"),
            ("PROVISION_IDENTITY", "provision:target"),
            ("SOURCE_ARTIFACT", "artifact:1"),
            ("PROVISION_VERSION", "version:source"),
            ("PROVISION_VERSION", "version:old"),
            ("PROVISION_VERSION", "version:new"),
        ]
    }


def _traversal_store(edge_types, *, star=False):
    seed: tuple[str, str] = ("DOCUMENT", "document:seed")
    nodes: dict[tuple[str, str], dict[str, Any]] = {
        seed: {"entity_type": seed[0], "entity_id": seed[1]}
    }
    edges, outgoing, incoming = {}, {}, {}
    current = seed
    for index, edge_type in enumerate(edge_types):
        edge_id = f"edge:{index:04d}"
        source = seed if star else current
        target = ("DOCUMENT", f"document:{index:04d}")
        nodes[target] = {"entity_type": target[0], "entity_id": target[1]}
        edges[edge_id] = {
            "edge_id": edge_id,
            "edge_type": edge_type,
            "source_entity_type": source[0],
            "source_entity_id": source[1],
            "target_entity_type": target[0],
            "target_entity_id": target[1],
        }
        outgoing.setdefault(source, []).append(edge_id)
        incoming.setdefault(target, []).append(edge_id)
        current = target
    return GraphStore(
        {
            "graph_role": "NORMATIVE",
            "graph_snapshot_id": "snapshot:1",
            "snapshot_cutoff": "2025-01-01",
        },
        nodes,
        edges,
        {key: tuple(sorted(value)) for key, value in outgoing.items()},
        {key: tuple(sorted(value)) for key, value in incoming.items()},
    )


def _traversal_query(required_edge_chains=()):
    return {
        "intent": "LEGAL_STATE",
        "snapshot_cutoff": "2025-01-01",
        "legal_as_of": "2024-01-01",
        "graph_snapshot_id": "snapshot:1",
        "required_edge_chains": list(required_edge_chains),
    }


def _traversal_seeds():
    return [
        {
            "source_entity_type": "DOCUMENT",
            "source_entity_id": "document:seed",
            "rank": 1,
            "unit_ids": [],
        }
    ]


def _traversal_config():
    return {
        "max_hops": 2,
        "max_nodes": 100,
        "candidate_budget": 100,
        "max_paths": 100,
        "max_physical_steps": 4,
    }


def test_expansion_lookup_budget_bounds_rejected_high_degree_edges():
    graph_store = _traversal_store(["DETAILS_OR_GUIDES"] * 20, star=True)
    result = retrieval_graph.expand_from_seeds(
        graph_store,
        {},
        _traversal_query(),
        _traversal_seeds(),
        _traversal_config(),
        work_budget=GraphTraversalBudget(max_nodes_examined=10, max_edges_examined=7),
    )

    examined = [row for row in result["decisions"] if row.get("edge_id")]
    exhausted = next(
        row for row in result["decisions"] if row["reason_code"] == "LOOKUP_BUDGET_EXHAUSTED"
    )
    assert [row["edge_id"] for row in examined] == [f"edge:{i:04d}" for i in range(7)]
    assert all(row["reason_code"] == "EDGE_ROLE_NOT_REQUIRED" for row in examined)
    assert exhausted["stage"] == "TRAVERSAL"
    assert exhausted["reason"] == "MAX_EDGES_EXAMINED"
    assert (exhausted["nodes_examined"], exhausted["edges_examined"]) == (1, 7)
    assert result["budget"]["work_budget"] == {
        "max_nodes_examined": 10,
        "max_edges_examined": 7,
        "start": {"nodes_examined": 0, "edges_examined": 0},
        "end": {"nodes_examined": 1, "edges_examined": 7},
    }


def test_expansion_edge_budget_processes_merged_incoming_edge_before_exhausting():
    graph_store = _traversal_store(["DETAILS_OR_GUIDES"], star=True)
    seed = ("DOCUMENT", "document:seed")
    incoming_source = ("DOCUMENT", "document:incoming")
    outgoing_target = ("DOCUMENT", "document:0000")
    graph_store = GraphStore(
        graph_store.manifest,
        {
            **graph_store.nodes,
            incoming_source: {"entity_type": incoming_source[0], "entity_id": incoming_source[1]},
        },
        {
            "edge:0000": {
                "edge_id": "edge:0000",
                "edge_type": "DETAILS_OR_GUIDES",
                "source_entity_type": incoming_source[0],
                "source_entity_id": incoming_source[1],
                "target_entity_type": seed[0],
                "target_entity_id": seed[1],
            },
            "edge:0001": {
                "edge_id": "edge:0001",
                "edge_type": "DETAILS_OR_GUIDES",
                "source_entity_type": seed[0],
                "source_entity_id": seed[1],
                "target_entity_type": outgoing_target[0],
                "target_entity_id": outgoing_target[1],
            },
        },
        {seed: ("edge:0001",)},
        {seed: ("edge:0000",)},
    )

    result = retrieval_graph.expand_from_seeds(
        graph_store,
        {},
        _traversal_query(),
        _traversal_seeds(),
        _traversal_config(),
        work_budget=GraphTraversalBudget(max_nodes_examined=10, max_edges_examined=1),
    )

    examined = [row for row in result["decisions"] if row.get("edge_id")]
    exhausted = next(
        row for row in result["decisions"] if row["reason_code"] == "LOOKUP_BUDGET_EXHAUSTED"
    )
    assert [(row["edge_id"], row["direction"], row["reason_code"]) for row in examined] == [
        ("edge:0000", "INCOMING", "EDGE_ROLE_NOT_REQUIRED")
    ]
    assert exhausted["stage"] == "TRAVERSAL"
    assert exhausted["reason"] == "MAX_EDGES_EXAMINED"
    assert (exhausted["nodes_examined"], exhausted["edges_examined"]) == (1, 1)
    assert result["budget"]["work_budget"]["end"] == {
        "nodes_examined": 1,
        "edges_examined": 1,
    }


def test_expansion_lookup_budget_counts_each_opened_state(monkeypatch):
    monkeypatch.setattr(retrieval_graph, "runtime_gate", lambda *_args, **_kwargs: None)
    result = retrieval_graph.expand_from_seeds(
        _traversal_store(["REFERENCES", "REFERENCES"]),
        {},
        _traversal_query(),
        _traversal_seeds(),
        _traversal_config(),
        work_budget=GraphTraversalBudget(max_nodes_examined=1, max_edges_examined=10),
    )

    exhausted = next(
        row for row in result["decisions"] if row["reason_code"] == "LOOKUP_BUDGET_EXHAUSTED"
    )
    assert exhausted["reason"] == "MAX_NODES_EXAMINED"
    assert (exhausted["nodes_examined"], exhausted["edges_examined"]) == (1, 1)
    assert result["budget"]["work_budget"]["end"] == {
        "nodes_examined": 1,
        "edges_examined": 1,
    }


def test_path_admission_budget_ignores_identity_and_provenance_only_paths(monkeypatch):
    monkeypatch.setattr(retrieval_graph, "runtime_gate", lambda *_args, **_kwargs: None)
    result = retrieval_graph.expand_from_seeds(
        _traversal_store(["HAS_VERSION", "ASSERTED_BY", "REFERENCES"], star=True),
        {},
        _traversal_query(),
        _traversal_seeds(),
        {**_traversal_config(), "max_paths": 1},
    )

    assert result["budget"]["path_count"] == 1
    assert [[step["edge_type"] for step in path["steps"]] for path in result["paths"]] == [
        ["REFERENCES"]
    ]
    decisions = {
        row["edge_id"]: row
        for row in result["decisions"]
        if row.get("edge_id") and row["reason_code"] == "ACCEPTED"
    }
    assert decisions["edge:0000"]["path_retained"] is False
    assert decisions["edge:0001"]["path_retained"] is False
    assert decisions["edge:0002"]["path_retained"] is True
    work = result["budget"]["work_budget"]
    assert work["end"]["nodes_examined"] <= work["max_nodes_examined"]
    assert work["end"]["edges_examined"] <= work["max_edges_examined"]


def test_expansion_reuses_query_budget_across_calls_and_records_replay_start():
    graph_store = _traversal_store(["DETAILS_OR_GUIDES"] * 10, star=True)
    work_budget = GraphTraversalBudget(max_nodes_examined=10, max_edges_examined=3)
    first = retrieval_graph.expand_from_seeds(
        graph_store,
        {},
        _traversal_query(),
        _traversal_seeds(),
        _traversal_config(),
        issue_id="issue-1",
        work_budget=work_budget,
    )
    second = retrieval_graph.expand_from_seeds(
        graph_store,
        {},
        _traversal_query(),
        _traversal_seeds(),
        _traversal_config(),
        issue_id="issue-2",
        work_budget=work_budget,
    )

    first_work_budget = first["budget"]["work_budget"]
    second_work_budget = second["budget"]["work_budget"]
    assert first_work_budget["end"] == {"nodes_examined": 1, "edges_examined": 3}
    assert second_work_budget["start"] == first_work_budget["end"]
    assert second_work_budget["end"] == {"nodes_examined": 2, "edges_examined": 3}
    assert second["decisions"][-1]["reason_code"] == "LOOKUP_BUDGET_EXHAUSTED"
    replay_start = second_work_budget["start"]
    replay_budget = GraphTraversalBudget(
        max_nodes_examined=second_work_budget["max_nodes_examined"],
        max_edges_examined=second_work_budget["max_edges_examined"],
        nodes_examined=replay_start["nodes_examined"],
        edges_examined=replay_start["edges_examined"],
    )
    replay = retrieval_graph.expand_from_seeds(
        graph_store,
        {},
        _traversal_query(),
        _traversal_seeds(),
        _traversal_config(),
        issue_id="issue-2",
        work_budget=replay_budget,
    )
    replay_work_budget = replay["budget"]["work_budget"]
    assert replay_work_budget["start"] == second_work_budget["start"]
    assert replay_work_budget["end"] == second_work_budget["end"]
    assert replay["decisions"] == second["decisions"]


@pytest.mark.parametrize(
    ("edge_types", "expected_paths", "rejected_edge"),
    [
        (["DETAILS_OR_GUIDES", "REFERENCES"], [], "edge:0000"),
        (["REFERENCES", "DEFINES_OR_EXPLAINS"], [["REFERENCES"]], "edge:0001"),
        (
            ["REFERENCES", "DETAILS_OR_GUIDES"],
            [["REFERENCES"], ["REFERENCES", "DETAILS_OR_GUIDES"]],
            None,
        ),
    ],
)
def test_required_edge_chain_follows_semantic_prefix(
    monkeypatch, edge_types, expected_paths, rejected_edge
):
    monkeypatch.setattr(retrieval_graph, "runtime_gate", lambda *_args, **_kwargs: None)
    query = _traversal_query([("REFERENCES", "DETAILS_OR_GUIDES")])
    result = retrieval_graph.expand_from_seeds(
        _traversal_store(edge_types),
        {},
        query,
        _traversal_seeds(),
        _traversal_config(),
    )

    assert [
        [step["edge_type"] for step in path["steps"]] for path in result["paths"]
    ] == expected_paths
    if rejected_edge:
        rejected = next(row for row in result["decisions"] if row.get("edge_id") == rejected_edge)
        assert rejected["reason_code"] == "EDGE_ROLE_NOT_REQUIRED"


def test_traversal_policy_requires_chain_prefix_but_keeps_role_authorized_edges():
    query = _traversal_query([("REFERENCES", "DETAILS_OR_GUIDES")])
    edge = {"edge_type": "DETAILS_OR_GUIDES"}

    assert retrieval_graph.traversal_policy(edge, query, "OUTGOING") == "EDGE_ROLE_NOT_REQUIRED"
    assert (
        retrieval_graph.traversal_policy(edge, query, "OUTGOING", semantic_chain=("REFERENCES",))
        is None
    )
    assert (
        retrieval_graph.traversal_policy(
            edge, query, "OUTGOING", semantic_chain=("DEFINES_OR_EXPLAINS",)
        )
        == "EDGE_ROLE_NOT_REQUIRED"
    )
    assert (
        retrieval_graph.traversal_policy(
            edge,
            query | {"required_evidence_roles": ["GUIDANCE"]},
            "OUTGOING",
            semantic_chain=("DEFINES_OR_EXPLAINS",),
        )
        is None
    )


def _action():
    return {
        "action_id": "action:1",
        "action_type": "AMEND",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_graph_eligible": True,
        "asserted_by_provision_id": "provision:source",
        "target_entity_type": "DOCUMENT",
        "target_entity_id": "document:target",
        "effective_date": "2025-01-01",
        "effective_date_bound_state": "KNOWN",
        "artifact_id": "artifact:1",
        "artifact_locator": "$.data.documentContent.content.html_elements[1]",
        "source_span_start": 0,
        "source_span_end": 7,
        "source_span_text": "Sửa đổi",
        "creates_version_id": "version:new",
        "ends_version_id": "version:old",
    }


def test_verified_action_emits_complete_path_and_deduplicates_shared_edges():
    assert hasattr(graph, "_content_action_edges")
    version = _version()
    edges, ledger = graph._content_action_edges(
        [_action(), _action()],
        {version["version_id"]: version},
        _nodes(),
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
    )
    assert not ledger
    assert {edge["edge_type"] for edge in edges} == {
        "AFFECTS",
        "ASSERTED_BY",
        "CREATES_VERSION",
        "ENDS_VERSION",
        "VERSION_SUCCESSION",
    }
    assert len(edges) == 5
    succession = next(edge for edge in edges if edge["edge_type"] == "VERSION_SUCCESSION")
    assert succession["source_entity_id"] == "version:old"
    assert succession["target_entity_id"] == "version:new"
    assert succession["via_action_id"] == "action:1"
    assert all(edge["normative_graph_eligible"] is False for edge in edges)


@pytest.mark.parametrize("change", [None, "hash", "segments", "ambiguous"])
def test_action_direct_span_rebinds_only_through_exact_source_segment(change):
    fragment = "10. Bổ sung Điều 26a sau Điều 26 như sau:"
    direct = "Tiêu đề. " + fragment
    composed = "Điều 1. Nội dung khoản con. " + fragment
    if change == "ambiguous":
        composed += " " + fragment
    version = _version(composed)
    start = direct.index("Bổ sung")
    segment_start = direct.index(fragment)
    locator = "$.data.documentContent.content.html_elements[2]"
    source = {
        "artifact_id": "artifact:1",
        "direct_content": direct,
        "direct_content_sha256": hashlib.sha256(direct.encode()).hexdigest(),
        "direct_content_segments": [
            {
                "start": segment_start,
                "end": len(direct),
                "locator": locator,
                "source_start": 0,
                "source_end": len(fragment),
            }
        ],
    }
    action = _action() | {
        "action_type": "ADD",
        "artifact_locator": locator,
        "source_span_start": start,
        "source_span_end": start + 7,
        "source_span_text": "Bổ sung",
        "source_content_hash": source["direct_content_sha256"],
        "source_span_segments": [
            {
                "start": start,
                "end": start + 7,
                "locator": locator,
                "source_start": 4,
                "source_end": 11,
            }
        ],
    }
    if change == "hash":
        action["source_content_hash"] = "0" * 64
    if change == "segments":
        action["source_span_segments"][0]["source_start"] = 0
    edges, ledger = graph._content_action_edges(
        [action],
        {version["version_id"]: version},
        _nodes(),
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
        source_nodes={"provision:source": source},
    )
    if change is not None:
        assert not edges
        assert ledger[0]["reason"] == "ACTION_SOURCE_BINDING_UNRESOLVED"
    else:
        assert not ledger
        edge = next(row for row in edges if row["edge_type"] == "AFFECTS")
        assert edge["source_span_start"] == composed.index("Bổ sung")
        assert edge["source_span_text"] == "Bổ sung"
        assert (
            edge["source_action_span_binding"]["source_content_hash"]
            == action["source_content_hash"]
        )
        assert action["source_span_start"] == start


@pytest.mark.parametrize("change", [None, "flag", "key", "anchor", "version"])
def test_added_identity_requires_verified_creator_and_exact_anchor(change):
    from types import SimpleNamespace

    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.retrieval.graph import _content_structural_proof_ok, validate_endpoint_links
    from labor_law_rag.retrieval.snapshot_validation import validate_graph as validate_snapshot

    source = _version("Bổ sung Điều 26a sau Điều 26 như sau:")
    provision_id = _stable_id("added-provision", "document:target", "ARTICLE:26a")
    digest = hashlib.sha256("Điều 26a. Nội dung bổ sung.".encode()).hexdigest()
    version_id = _stable_id("provision-version", provision_id, digest)
    added = {
        "version_id": version_id,
        "provision_id": provision_id,
        "target_document_id": "document:target",
        "structure_key": ["ARTICLE:26a"],
        "content_hash": digest,
        "version_kind": "ADDING_SOURCE_NEW_PROVISION",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "addition_anchor": {
            "new_structure_key": ["ARTICLE:26a"],
            "anchor_structure_key": ["ARTICLE:26"],
            "anchor_kind": "AFTER",
            "source_node_candidate_ids": ["candidate:anchor"],
            "resolution_status": "EXACT_ANCHOR_MATCH",
        },
    }
    nodes = _nodes()
    nodes.pop(("PROVISION_VERSION", "version:source"))
    nodes[("SOURCE_ARTIFACT", "artifact:1")]["sha256"] = "a" * 64
    nodes[("PROVISION_VERSION", version_id)] = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": version_id,
        "provision_id": provision_id,
        "content_hash": digest,
        "text_raw": "Điều 26a. Nội dung bổ sung.",
        "snapshot_id": "snapshot_2026-09-04",
    }
    anchor = nodes[("PROVISION_IDENTITY", "provision:target")]
    anchor.update(
        document_id="document:target",
        structural_type="ARTICLE",
        label="26",
        path=["ARTICLE:26"],
        parent_id=None,
        source_node_candidate_id="candidate:anchor",
    )
    anchor["source_structure_binding"] = {
        "node_candidate_id": "candidate:anchor",
        "document_id": "document:target",
        "source_locator": source["artifact_locator"],
        "source_content_sha256": "b" * 64,
        "artifact_id": "artifact:1",
        "artifact_sha256": "a" * 64,
        "source_element_indexes": [1],
        "structure_verification_status": "CANDIDATE",
    }
    action = _action() | {
        "action_type": "ADD",
        "source_span_text": "Bổ sung",
        "creates_version_id": version_id,
        "ends_version_id": None,
    }
    action_edges, ledger = graph._content_action_edges(
        [action],
        {source["version_id"]: source},
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
    )
    assert not ledger
    if change == "flag":
        added["normative_transition_eligible"] = False
    if change == "key":
        added["structure_key"] = ["ARTICLE:27a"]
    if change == "anchor":
        added["addition_anchor"]["source_node_candidate_ids"] = ["candidate:missing"]
    if change == "version":
        added["content_hash"] = "0" * 64
    new_edges, reasons = graph._content_added_identity_edges(
        {version_id: added}, nodes, action_edges, "snapshot_2026-09-04"
    )
    if change:
        assert not new_edges
        assert ("PROVISION_IDENTITY", provision_id) not in nodes
        assert reasons[0]["reason"] == "ADDED_IDENTITY_BINDING_UNRESOLVED"
    else:
        assert not reasons
        assert len(new_edges) == 1
        identity = nodes[("PROVISION_IDENTITY", provision_id)]
        assert identity["label"] == "26a"
        assert identity["normative_graph_eligible"] is False
        assert "source_node_candidate_id" not in identity
        combined = action_edges + new_edges
        store = cast(
            GraphStore, SimpleNamespace(nodes=nodes, edges={e["edge_id"]: e for e in combined})
        )
        assert _content_structural_proof_ok(new_edges[0], store)
        validate_endpoint_links(list(nodes.values()), combined, graph_role="CONTENT_QUERY_SCOPED")
        graph.validate_graph(
            list(nodes.values()), combined, "snapshot_2026-09-04", graph_role="CONTENT_QUERY_SCOPED"
        )
        validate_snapshot(
            list(nodes.values()), combined, "snapshot_2026-09-04", graph_role="CONTENT_QUERY_SCOPED"
        )
        creator = next(e for e in action_edges if e["edge_type"] == "CREATES_VERSION")
        for field, value in (
            ("source_span_text", "Bãi bỏ"),
            ("verification_status", "CANDIDATE"),
            ("start_bound_state", "UNKNOWN"),
        ):
            previous = creator[field]
            creator[field] = value
            assert not _content_structural_proof_ok(new_edges[0], store)
            with pytest.raises(graph.GraphMaterializationError, match="addition edge"):
                graph.validate_graph(
                    list(nodes.values()),
                    combined,
                    "snapshot_2026-09-04",
                    graph_role="CONTENT_QUERY_SCOPED",
                )
            creator[field] = previous


@pytest.mark.parametrize(
    ("structure_key", "anchor_key", "anchor_type", "anchor_label", "leaf_type", "leaf_label"),
    [
        (["ARTICLE:13", "CLAUSE:4"], ["ARTICLE:13"], "ARTICLE", "13", "CLAUSE", "4"),
        (
            ["ARTICLE:7", "CLAUSE:2", "POINT:c"],
            ["ARTICLE:7", "CLAUSE:2"],
            "CLAUSE",
            "2",
            "POINT",
            "c",
        ),
        (["ARTICLE:2", "CLAUSE:3"], ["ARTICLE:2"], "ARTICLE", "2", "CLAUSE", "3"),
    ],
)
def test_added_identity_supports_verified_parent_anchor(
    structure_key, anchor_key, anchor_type, anchor_label, leaf_type, leaf_label
):
    from types import SimpleNamespace

    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.retrieval.graph import _content_structural_proof_ok, validate_endpoint_links
    from labor_law_rag.retrieval.snapshot_validation import validate_graph as validate_snapshot

    source = _version("Bổ sung khoản mới.")
    provision_id = _stable_id("added-provision", "document:target", *structure_key)
    text = "Nội dung bổ sung đã được xác minh."
    digest = hashlib.sha256(text.encode()).hexdigest()
    version_id = _stable_id("provision-version", provision_id, digest)
    added = {
        "version_id": version_id,
        "provision_id": provision_id,
        "target_document_id": "document:target",
        "structure_key": structure_key,
        "content_hash": digest,
        "version_kind": "ADDING_SOURCE_NEW_PROVISION",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "addition_anchor": {
            "new_structure_key": structure_key,
            "anchor_structure_key": anchor_key,
            "anchor_kind": "PARENT",
            "source_node_candidate_ids": ["candidate:anchor"],
            "resolution_status": "EXACT_ANCHOR_MATCH",
        },
    }
    nodes = _nodes()
    nodes.pop(("PROVISION_VERSION", source["version_id"]))
    nodes[("SOURCE_ARTIFACT", "artifact:1")]["sha256"] = "a" * 64
    nodes[("PROVISION_VERSION", version_id)] = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": version_id,
        "provision_id": provision_id,
        "content_hash": digest,
        "text_raw": text,
        "snapshot_id": "snapshot_2026-09-04",
    }
    if anchor_type == "CLAUSE":
        nodes[("PROVISION_IDENTITY", "provision:article")] = {
            "entity_type": "PROVISION_IDENTITY",
            "entity_id": "provision:article",
            "snapshot_id": "snapshot_2026-09-04",
            "document_id": "document:target",
            "structural_type": "ARTICLE",
            "label": anchor_key[0].split(":", 1)[1],
            "path": [anchor_key[0]],
            "parent_id": None,
            "source_node_candidate_id": "candidate:article",
        }
    anchor_id = "provision:target"
    anchor = nodes[("PROVISION_IDENTITY", anchor_id)]
    anchor.update(
        document_id="document:target",
        structural_type=anchor_type,
        label=anchor_label,
        path=anchor_key,
        parent_id="provision:article" if anchor_type == "CLAUSE" else None,
        source_node_candidate_id="candidate:anchor",
    )
    for candidate_id, path, node_type, label, parent_id in [
        (
            "candidate:anchor",
            anchor_key,
            anchor_type,
            anchor_label,
            anchor.get("parent_id"),
        ),
        *(
            [
                (
                    "candidate:article",
                    [anchor_key[0]],
                    "ARTICLE",
                    anchor_key[0].split(":", 1)[1],
                    None,
                )
            ]
            if anchor_type == "CLAUSE"
            else []
        ),
    ]:
        identity = nodes[
            (
                "PROVISION_IDENTITY",
                "provision:article"
                if node_type == "ARTICLE" and anchor_type == "CLAUSE"
                else anchor_id,
            )
        ]
        identity["source_structure_binding"] = {
            "node_candidate_id": candidate_id,
            "document_id": "document:target",
            "source_locator": source["artifact_locator"],
            "source_content_sha256": "b" * 64,
            "artifact_id": "artifact:1",
            "artifact_sha256": "a" * 64,
            "source_element_indexes": [1],
            "structure_verification_status": "CANDIDATE",
        }
        assert identity["path"] == path
        assert identity["structural_type"] == node_type
        assert identity["label"] == label
        assert identity["parent_id"] == parent_id

    action = _action() | {
        "action_type": "ADD",
        "source_span_text": "Bổ sung",
        "creates_version_id": version_id,
        "ends_version_id": None,
    }
    action_edges, action_ledger = graph._content_action_edges(
        [action],
        {source["version_id"]: source},
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
    )
    assert not action_ledger
    new_edges, ledger = graph._content_added_identity_edges(
        {version_id: added}, nodes, action_edges, "snapshot_2026-09-04"
    )

    assert not ledger
    assert {edge["edge_type"] for edge in new_edges} == {"CONTAINS", "STRUCTURAL_PARENT"}
    identity = nodes[("PROVISION_IDENTITY", provision_id)]
    assert identity["structural_type"] == leaf_type
    assert identity["label"] == leaf_label
    assert identity["path"] == anchor_key + [structure_key[-1]]
    assert identity["parent_id"] == anchor_id
    assert identity["normative_graph_eligible"] is False
    combined = action_edges + new_edges
    store = cast(
        GraphStore, SimpleNamespace(nodes=nodes, edges={edge["edge_id"]: edge for edge in combined})
    )
    assert all(_content_structural_proof_ok(edge, store) for edge in new_edges)
    validate_endpoint_links(list(nodes.values()), combined, graph_role="CONTENT_QUERY_SCOPED")
    graph.validate_graph(
        list(nodes.values()), combined, "snapshot_2026-09-04", graph_role="CONTENT_QUERY_SCOPED"
    )
    validate_snapshot(
        list(nodes.values()), combined, "snapshot_2026-09-04", graph_role="CONTENT_QUERY_SCOPED"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"verification_status": "CANDIDATE"},
        {"verification_status": "NOT_VERIFIED"},
        {"normative_graph_eligible": False},
        {"effective_date_bound_state": "UNKNOWN"},
        {"effective_date": "invalid"},
        {"source_span_text": "Bãi bỏ"},
        {"artifact_locator": "$.data.documentContent.content.html_elements[99]"},
    ],
)
def test_action_without_verified_source_or_time_keeps_no_semantic_edges(change):
    assert hasattr(graph, "_content_action_edges")
    version = _version()
    edges, ledger = graph._content_action_edges(
        [_action() | change],
        {version["version_id"]: version},
        _nodes(),
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
    )
    assert edges == []
    assert ledger


def test_composed_relation_accepts_bound_nonfirst_locator_with_exact_span():
    assert hasattr(graph, "_content_relation_edges")
    version = _version("Điều 1. Dẫn chiếu 01/2025/QH15.")
    text = version["text_normalized"]
    start = text.index("01/2025/QH15")
    row = {
        "relation_id": "relation:1",
        "normative_graph_eligible": True,
        "relation_type": "REFERENCES",
        "source_version_id": version["version_id"],
        "source_version_content_hash": version["content_hash"],
        "source_version_binding_status": "DIRECT_PROVISION_VERSION",
        "artifact_id": "artifact:1",
        "artifact_locator": "$.data.documentContent.content.html_elements[2]",
        "source_span_start": start,
        "source_span_end": start + 12,
        "source_span_text": "01/2025/QH15",
        "source_verification_status": "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
        "temporal_verification_status": "VERIFIED_SOURCE_VERSION_INTERVAL",
        "start_bound_state": "KNOWN",
        "end_bound_state": "KNOWN",
        "valid_from": "2025-01-01",
        "valid_to": "2026-01-01",
        "context_relation_type": "REFERENCES",
        "target_entity_type": "DOCUMENT",
        "target_entity_id": "document:target",
    }
    row["source_span_end"] = start + len(row["source_span_text"])
    edges, ledger = graph._content_relation_edges(
        [row], {version["version_id"]: _unit(version)}, _nodes(), "snapshot_2026-09-04"
    )
    assert not ledger
    assert len(edges) == 1
    assert edges[0]["artifact_locator"].endswith("[2]")
    blocked = _unit(version) | {
        "temporal": {"blocking_transition_candidate_ids": ["transition:blocked"]}
    }
    blocked_edges, blocked_ledger = graph._content_relation_edges(
        [row], {version["version_id"]: blocked}, _nodes(), "snapshot_2026-09-04"
    )
    assert blocked_edges == []
    assert blocked_ledger[0]["reason"] == "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED"
    assert blocked_ledger[0]["blocking_transition_candidate_ids"] == ["transition:blocked"]
    for change in [
        {"artifact_locator": "$.other.html_elements[2]"},
        {"source_span_text": "02/2025/QH15"},
        {"temporal_verification_status": "UNKNOWN"},
        {
            "normative_graph_eligible": False,
            "blocking_transition_candidate_ids": ["transition:unresolved"],
        },
        {"relation_type": "DETAILS_OR_GUIDES"},
    ]:
        rejected, reasons = graph._content_relation_edges(
            [row | change], {version["version_id"]: _unit(version)}, _nodes(), "snapshot_2026-09-04"
        )
        assert rejected == []
        assert reasons


@pytest.mark.parametrize(
    ("node_provision_id", "legal_basis_provision_id", "expected_source_binding"),
    [
        ("provision:source", "provision:source", "BOUND"),
        (
            "provision:source",
            "provision:other",
            "SOURCE_VERSION_LEGAL_BASIS_MISMATCH",
        ),
    ],
)
def test_details_relation_keeps_document_target_outside_schema_and_reports_source_pv_binding(
    node_provision_id, legal_basis_provision_id, expected_source_binding
):
    version = _version("Thông tư hướng dẫn Nghị định 05/2015/NĐ-CP.")
    text = version["text_normalized"]
    span = "05/2015/NĐ-CP"
    start = text.index(span)
    row = {
        "relation_id": "relation:details-document-endpoint",
        "normative_graph_eligible": True,
        "relation_type": "DETAILS_OR_GUIDES",
        "source_entity_type": "DOCUMENT",
        "source_entity_id": "document:source",
        "target_entity_type": "DOCUMENT",
        "target_entity_id": "document:target",
        "source_version_id": version["version_id"],
        "legal_basis_provision_id": legal_basis_provision_id,
        "source_version_content_hash": version["content_hash"],
        "source_version_binding_status": "DIRECT_PROVISION_VERSION",
        "artifact_id": "artifact:1",
        "artifact_locator": version["source_content_verification"]["source_locator"],
        "source_span_start": start,
        "source_span_end": start + len(span),
        "source_span_text": span,
        "source_verification_status": "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
        "temporal_verification_status": "VERIFIED_SOURCE_VERSION_INTERVAL",
        "start_bound_state": "KNOWN",
        "end_bound_state": "OPEN_ENDED_VERIFIED",
        "valid_from": "2015-01-01",
        "valid_to": None,
        "context_relation_type": "DETAILS_OR_GUIDES",
    }
    nodes = _nodes()
    nodes[("PROVISION_VERSION", version["version_id"])]["provision_id"] = node_provision_id

    edges, ledger = graph._content_relation_edges(
        [row], {version["version_id"]: _unit(version)}, nodes, "snapshot_2026-09-04"
    )

    assert edges == []
    assert ledger[0]["reason"] == "RELATION_ENDPOINT_OR_BINDING_MISSING"
    assert ledger[0]["source_endpoint"] == {
        "entity_type": "PROVISION_VERSION",
        "entity_id": version["version_id"],
        "provision_id": node_provision_id,
        "legal_basis_provision_id": legal_basis_provision_id,
        "binding_status": expected_source_binding,
    }
    assert ledger[0]["target_endpoint"] == {
        "entity_type": "DOCUMENT",
        "entity_id": "document:target",
        "binding_status": "TARGET_TYPE_OUTSIDE_SCHEMA",
    }


def test_relation_source_context_replays_from_checked_structure_without_logical_unit(tmp_path):
    from collections import Counter
    from io import StringIO

    from labor_law_rag.temporal.reconstruct import _write_structure_snapshot

    text = "Căn cứ Nghị định 01/2025/QH15 quy định nội dung này."
    locator = "$.data.documentContent.content.html_elements[4]"
    node = {
        "node_candidate_id": "candidate:source",
        "document_id": "document:source",
        "parent_node_candidate_id": None,
        "node_type": "ARTICLE",
        "label_raw": "1",
        "heading_text": "Điều 1.",
        "node_order": 1,
        "structure_path": ["ARTICLE:1"],
        "artifact_id": "artifact:1",
        "source_content_sha256": "a" * 64,
        "source_locator": locator,
        "source_element_indexes": [4],
        "direct_content": text,
        "direct_content_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "direct_content_element_indexes": [4],
        "direct_content_segments": [
            {
                "start": 0,
                "end": len(text),
                "element_index": 4,
                "source_start": 0,
                "source_end": len(text),
            }
        ],
    }
    structure_path = tmp_path / "structure_candidates.jsonl"
    structure_path.write_text(json.dumps(node, ensure_ascii=False) + "\n", encoding="utf-8")
    names = (
        "provision_identities.jsonl",
        "provision_versions.jsonl",
        "effectivity_intervals.jsonl",
    )
    output = {name: StringIO() for name in names}
    _write_structure_snapshot(output, Counter(), {}, structure_path)
    identity = json.loads(output[names[0]].getvalue())
    version = json.loads(output[names[1]].getvalue())
    version_id = version["version_id"]
    versions = {version_id: version}

    graph._bind_content_source_versions(
        versions,
        {},
        {identity["provision_id"]: identity},
        structure_path,
        {"artifact:1": {"sha256": "b" * 64}},
        [],
        required_version_ids={version_id},
    )

    relation_text = "01/2025/QH15"
    start = text.index(relation_text)
    relation = {
        "relation_id": "relation:structure-only-source",
        "normative_graph_eligible": True,
        "relation_type": "REFERENCES",
        "source_version_id": version_id,
        "legal_basis_provision_id": identity["provision_id"],
        "source_version_content_hash": version["content_hash"],
        "source_version_binding_status": "DIRECT_PROVISION_VERSION",
        "artifact_id": "artifact:1",
        "artifact_locator": locator,
        "source_span_start": start,
        "source_span_end": start + len(relation_text),
        "source_span_text": relation_text,
        "source_verification_status": "SOURCE_SPAN_VERIFIED_TEMPORAL_UNRESOLVED",
        "temporal_verification_status": "VERIFIED_SOURCE_VERSION_INTERVAL",
        "start_bound_state": "KNOWN",
        "end_bound_state": "KNOWN",
        "valid_from": "2025-01-01",
        "valid_to": "2026-01-01",
        "context_relation_type": "REFERENCES",
        "blocking_transition_candidate_ids": [],
        "target_entity_type": "DOCUMENT",
        "target_entity_id": "document:target",
    }
    nodes = _nodes()
    nodes[("PROVISION_VERSION", version_id)] = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": version_id,
        "snapshot_id": "snapshot_2026-09-04",
        "provision_id": identity["provision_id"],
    }

    edges, ledger = graph._content_relation_edges(
        [relation],
        {},
        nodes,
        "snapshot_2026-09-04",
        versions=versions,
    )

    assert not ledger
    assert len(edges) == 1
    assert edges[0]["source_version_binding_status"] == "BOUND"
    assert edges[0]["source_content_verification"]["verification_basis"] == (
        "VALIDATED_STRUCTURE_STAGE_BINDING"
    )
    assert edges[0]["valid_from"] == "2025-01-01"
    assert edges[0]["valid_to"] == "2026-01-01"


def test_relation_binding_maps_normalized_context_to_exact_version_offsets():
    version = _version("Điều 1. Căn cứ Luật Lao động.")
    evidence = {
        "artifact_id": "artifact:1",
        "artifact_locator": "$.data.documentContent.content.html_elements[2]",
        "source_span_text": "căn cứ luật lao động.",
        "normalized_text_span_start": 7,
        "normalized_text_span_end": 20,
    }
    result = _bind_source_version(
        evidence, "document:source", {("document:source", "artifact:1", 2): [version]}
    )
    assert result.get("source_span_text") == "Luật Lao động"
    assert result.get("source_span_start") == 15
    assert result.get("source_span_end") == 28


@pytest.mark.parametrize(
    "receipt_kind",
    [
        "legacy",
        "source_context",
        "source_context_existing",
        "corpus",
        "snapshot_article_roster",
        "stale_snapshot_roster",
        "stale_transition",
        "stale_structure",
        "wrong_manifest",
    ],
)
def test_content_materializer_builds_action_path_from_bound_stages(tmp_path, receipt_kind):
    import json

    from tests.integration.test_graph_materialization import _write_stage

    root = tmp_path / "data/processed/expand/2026-09-04/offline"
    root.mkdir(parents=True)
    version = _version()
    source_context = receipt_kind in {"source_context", "source_context_existing"}
    existing_context = receipt_kind == "source_context_existing"
    source_provision_id = "provision:source"
    if source_context:
        from labor_law_rag.parsing.vbpl import _stable_id

        source_provision_id = _stable_id("provision", "candidate:source")
        version["provision_id"] = source_provision_id
        version["version_id"] = _stable_id(
            "provision-version", source_provision_id, version["content_hash"]
        )
    old = _version("Nội dung cũ.") | {
        "version_id": "version:old",
        "provision_id": "provision:target",
    }
    new = _version("Nội dung mới.") | {
        "version_id": "version:new",
        "provision_id": "provision:target",
    }
    versions = [version, old, new]
    units = [
        _unit(row) | {"source_entity_type": "PROVISION_VERSION", "unit_id": row["version_id"]}
        for row in versions
        if row is not version
    ]
    units.append(
        {
            "source_entity_type": "LEGISLATIVE_ACTION",
            "source_entity_id": "action:1",
            "unit_id": "unit:action",
            "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
            "provenance": {},
            "temporal": {},
        }
    )
    artifacts = [
        {
            "artifact_id": "artifact:1",
            "sha256": "a" * 64,
            "source_id": "VBPL",
            "source_url": "https://example.test/source",
            "retrieved_at": "2026-01-01T00:00:00Z",
            "media_type": "application/json",
        }
    ]
    manifest = tmp_path / "source_manifest.json"
    manifest.write_text(
        json.dumps({"status": "SUCCEEDED", "snapshot_cutoff": "2026-09-04", "artifacts": artifacts})
    )
    catalog = tmp_path / "catalog.json"
    catalog.write_text("{}")
    identities: list[dict[str, Any]] = [
        {
            "provision_id": "provision:" + kind,
            "document_id": "document:target",
            "node_type": "ARTICLE",
            "source_node_candidate_id": "candidate:" + kind,
        }
        for kind in ("source", "target")
    ]
    structure = [
        {
            "node_candidate_id": "candidate:" + kind,
            "document_id": "document:target",
            "node_type": "ARTICLE",
            "verification_status": "CANDIDATE",
            "artifact_id": "artifact:1",
            "source_locator": version["artifact_locator"],
            "source_content_sha256": "b" * 64,
            "source_element_indexes": [1, 2],
        }
        for kind in ("source", "target")
    ]
    action = _action()
    if source_context:
        action["asserted_by_provision_id"] = source_provision_id
        identities[0].update(
            {
                "provision_id": source_provision_id,
                "path_raw": ["ARTICLE:1"],
                "parent_id": None,
                "temporal_evidence_role": "ACTION_SOURCE_CONTEXT",
            }
        )
        structure[0].update(
            {
                "node_order": 1,
                "label_raw": "1",
                "heading_text": "Điều 1.",
                "structure_path": ["ARTICLE:1"],
                "direct_content": version["text_normalized"],
                "direct_content_sha256": version["content_hash"],
                "direct_content_element_indexes": [1],
                "direct_content_segments": [
                    {
                        "element_index": 1,
                        "start": 0,
                        "end": len(version["text_normalized"]),
                        "source_start": 0,
                        "source_end": len(version["text_normalized"]),
                        "locator": version["artifact_locator"],
                    }
                ],
            }
        )
        from collections import Counter
        from io import StringIO

        from labor_law_rag.temporal.reconstruct import _write_structure_snapshot

        source_structure = tmp_path / "source_identity_structure.jsonl"
        source_structure.write_text(json.dumps(structure[0], ensure_ascii=False) + "\n")
        source_outputs = {
            name: StringIO()
            for name in (
                "provision_identities.jsonl",
                "provision_versions.jsonl",
                "effectivity_intervals.jsonl",
            )
        }
        _write_structure_snapshot(source_outputs, Counter(), {}, source_structure)
        identities[0] = json.loads(source_outputs["provision_identities.jsonl"].getvalue())
        assert identities[0]["provision_id"] == source_provision_id
        identities[0]["temporal_evidence_role"] = "ACTION_SOURCE_CONTEXT"
        if existing_context:
            version = json.loads(source_outputs["provision_versions.jsonl"].getvalue())
    outputs = {
        "identity": {
            "documents.jsonl": [{"document_id": "document:target", "artifact_id": "artifact:1"}]
        },
        "structure": {"structure_candidates.jsonl": structure},
        "reconstruction": {
            "provision_identities.jsonl": identities,
            "provision_versions.jsonl": (
                [old] if source_context and not existing_context else [version, old]
            ),
            "effectivity_intervals.jsonl": [],
        },
        "promotion": {
            "normative_provision_versions.jsonl": [
                new
                | {
                    "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
                    "evidence": [{"artifact_id": "artifact:1"}],
                }
            ]
        },
        "domain_scope": {
            "verified_action_domain_decisions.jsonl": [action],
            "provision_domain_decisions.jsonl": [],
        },
        "domain_boundary": {
            "boundary_provision_domain_decisions.jsonl": [],
            "boundary_normative_legislative_actions.jsonl": [],
            "domain_temporal_effectivity_intervals.jsonl": [],
            "domain_temporal_provision_versions.jsonl": [],
        },
        "domain_relations": {"source_verified_domain_relations.jsonl": []},
        "relation_intervals": {"normative_domain_relations.jsonl": []},
    }
    current = receipt_kind not in {"legacy", "source_context", "source_context_existing"}
    if current:
        outputs["domain_scope"]["domain_normative_legislative_actions.jsonl"] = [_action()]
        outputs["domain_scope"]["verified_action_domain_decisions.jsonl"] = []
        outputs["transitions"] = {"provision_transition_candidates.jsonl": []}
        units.append(
            _unit(version) | {"source_entity_type": "PROVISION_VERSION", "unit_id": "unit:source"}
        )
        version.pop("source_content_verification")
    for stage, rows in outputs.items():
        _write_stage(root, stage, rows=rows, catalog_path=str(catalog))
    names = {
        "boundary_provision_domain_decisions.jsonl": "domain_boundary/boundary_provision_domain_decisions.jsonl",
        "domain_boundary_actions.jsonl": "domain_boundary/boundary_normative_legislative_actions.jsonl",
        "domain_scope_actions.jsonl": "domain_scope/verified_action_domain_decisions.jsonl",
        "domain_scope_provision_decisions.jsonl": "domain_scope/provision_domain_decisions.jsonl",
        "domain_temporal_intervals.jsonl": "domain_boundary/domain_temporal_effectivity_intervals.jsonl",
        "domain_temporal_versions.jsonl": "domain_boundary/domain_temporal_provision_versions.jsonl",
        "identity_documents.jsonl": "identity/documents.jsonl",
        "normative_domain_relations.jsonl": "relation_intervals/normative_domain_relations.jsonl",
        "reconstruction_effectivity_intervals.jsonl": "reconstruction/effectivity_intervals.jsonl",
        "reconstruction_provision_identities.jsonl": "reconstruction/provision_identities.jsonl",
        "reconstruction_provision_versions.jsonl": "reconstruction/provision_versions.jsonl",
    }
    if current:
        names |= {
            "domain_scope_actions.jsonl": "domain_scope/domain_normative_legislative_actions.jsonl",
            "structure_candidates.jsonl": "structure/structure_candidates.jsonl",
            "transition_provision_transition_candidates.jsonl": "transitions/provision_transition_candidates.jsonl",
        }
    inputs = {key: graph._sha256(root / value) for key, value in names.items()}
    inputs |= {
        "catalog.json": graph._sha256(catalog),
        "source_manifest.json": graph._sha256(manifest),
    }
    _write_stage(
        root,
        "logical_units",
        rows={"logical_retrieval_units.jsonl": units},
        inputs=inputs,
        schema_version=2 if current else 1,
    )
    consumers = {
        stage: {"path": str(root / stage), "run_sha256": graph._sha256(root / stage / "run.json")}
        for stage in ("domain_relations", "domain_boundary", "relation_intervals", "logical_units")
    }
    receipt = root / "domain_scope/scope_receipt.json"
    receipt.write_text(
        json.dumps(
            {
                "status": "SUCCEEDED_WITH_ACCEPTED_UNKNOWN_EXCLUSIONS",
                "consumer_stages": consumers,
                "reused_scope": {
                    "path": str(root / "domain_scope"),
                    "run_sha256": graph._sha256(root / "domain_scope/run.json"),
                },
            }
        )
    )
    kwargs = {stage + "_dir": root / stage for stage in outputs}
    kwargs |= {
        "logical_units_dir": root / "logical_units",
        "project_root": tmp_path,
        "original_project_root": tmp_path,
        "scope_receipt_path": receipt,
        "source_manifest_path": manifest,
    }
    if current:
        from labor_law_rag.corpus.export import STAGES, _fingerprint, _inventory

        (root / "catalog").mkdir()
        (root / "catalog/expanded.json").write_bytes(catalog.read_bytes())
        for stage, bindings in {
            "promotion": {
                "transition_provision_transition_candidates.jsonl": inputs[
                    "transition_provision_transition_candidates.jsonl"
                ]
            },
            "relation_intervals": {
                "source_verified_relations": graph._sha256(
                    root / "domain_relations/source_verified_domain_relations.jsonl"
                )
            },
        }.items():
            path = root / stage / "run.json"
            run = json.loads(path.read_text())
            run["inputs"] = bindings
            if receipt_kind == "stale_transition" and stage == "promotion":
                run["inputs"]["transition_provision_transition_candidates.jsonl"] = "0" * 64
            path.write_text(json.dumps(run))
        if receipt_kind == "stale_structure":
            path = root / "logical_units/run.json"
            run = json.loads(path.read_text())
            run["inputs"]["structure_candidates.jsonl"] = "0" * 64
            path.write_text(json.dumps(run))
        if receipt_kind in {"snapshot_article_roster", "stale_snapshot_roster"}:
            _write_stage(root, "snapshot_articles", rows={"logical_retrieval_units.jsonl": []})
            article_path = root / "snapshot_articles/logical_retrieval_units.jsonl"
            path = root / "logical_units/run.json"
            run = json.loads(path.read_text())
            run["inputs"]["snapshot_article_units.jsonl"] = graph._sha256(article_path)
            if receipt_kind == "stale_snapshot_roster":
                run["inputs"]["snapshot_article_units.jsonl"] = "0" * 64
            run["snapshot_content_scope"] = {
                "basis": "LOCKED_SOURCE_ARTICLE_INVENTORY",
                "article_units_path": str(article_path),
                "normative_scope_preserved": True,
            }
            path.write_text(json.dumps(run))
        corpus_manifest = root / "manifest.json"
        corpus_manifest.write_text(
            json.dumps(
                {
                    "schema_version": "expand-corpus.v2",
                    "namespace": "expand",
                    "status": "EXPORTED_VERIFIED",
                    "snapshot_cutoff": "2026-09-04",
                    "files": _inventory(root, include=STAGES),
                    "source_manifest": {"path": str(manifest), **_fingerprint(manifest)},
                }
            )
        )
        kwargs.pop("scope_receipt_path")
        kwargs["corpus_manifest_path"] = corpus_manifest
        if receipt_kind == "wrong_manifest":
            other_manifest = root / "other_manifest.json"
            other_manifest.write_text(json.dumps({"status": "EXPORTED_VERIFIED"}))
            kwargs["corpus_manifest_path"] = other_manifest
    if receipt_kind == "wrong_manifest":
        with pytest.raises(graph.GraphMaterializationError, match="manifest.json"):
            graph.materialize_content_query_graph(tmp_path / "graph", **kwargs)
        assert not (tmp_path / "graph").exists()
        return
    if receipt_kind.startswith("stale_"):
        with pytest.raises(
            graph.GraphMaterializationError,
            match="lineage transitions|structure_candidates|snapshot_article_units",
        ):
            graph.materialize_content_query_graph(tmp_path / "graph", **kwargs)
        assert not (tmp_path / "graph").exists()
        return
    result = graph.materialize_content_query_graph(tmp_path / "graph", **kwargs)
    assert result["counts"]["edge_type"]["AFFECTS"] == 1
    assert result["counts"]["edge_type"]["CREATES_VERSION"] == 1
    assert result["counts"]["edge_type"]["ENDS_VERSION"] == 1
    assert result["counts"]["edge_type"]["VERSION_SUCCESSION"] == 1
    node_rows = [json.loads(line) for line in (tmp_path / "graph/graph_nodes.jsonl").open()]
    created = next(row for row in node_rows if row["entity_id"] == "version:new")
    assert created["provision_id"] == "provision:target"
    assert result["counts"]["edge_type"]["HAS_VERSION"] == 3
    assert result["graph_role"] == "CONTENT_QUERY_SCOPED"
    assert "normative_graph_status" not in result
    from labor_law_rag.retrieval.graph import GraphStore, _content_structural_proof_ok

    loaded = GraphStore.load(tmp_path / "graph", project_root=tmp_path)
    assert len(loaded.edges) == result["counts"]["edges"]
    assert all(
        _content_structural_proof_ok(edge, loaded)
        for edge in loaded.edges.values()
        if edge["edge_type"] == "HAS_VERSION"
    )
    promoted_link = next(
        edge
        for edge in loaded.edges.values()
        if edge["edge_type"] == "HAS_VERSION" and edge["target_entity_id"] == "version:new"
    )
    assert promoted_link["source_structure_binding"]["version_mapping_stage"] == "promotion"
    assert promoted_link["source_structure_binding"]["version_mapping_sha256"] == graph._sha256(
        root / "promotion/normative_provision_versions.jsonl"
    )
    if source_context:
        link = next(
            edge
            for edge in loaded.edges.values()
            if edge["edge_type"] == "HAS_VERSION"
            and edge["target_entity_id"] == version["version_id"]
        )
        binding = link["source_structure_binding"]
        owner_stage = "reconstruction" if existing_context else "structure"
        owner_filename = (
            "provision_versions.jsonl" if existing_context else "structure_candidates.jsonl"
        )
        assert binding["version_mapping_stage"] == owner_stage
        assert binding["version_mapping_sha256"] == graph._sha256(
            root / owner_stage / owner_filename
        )
        context = loaded.nodes[("PROVISION_VERSION", version["version_id"])]
        assert (
            context["content_origin"] == "SOURCE_CONTEXT"
            and context["normative_graph_eligible"] is False
        )
        previous = context["text_raw"]
        context["text_raw"] = previous + " Nội dung giả."
        assert not _content_structural_proof_ok(link, loaded)
        context["text_raw"] = previous
        previous_hash = binding["version_mapping_sha256"]
        binding["version_mapping_sha256"] = "0" * 64
        assert not _content_structural_proof_ok(link, loaded)
        binding["version_mapping_sha256"] = previous_hash
        if existing_context:
            proof = context["source_content_verification"]
            proof["source_element_indexes"] = [999]
            assert not _content_structural_proof_ok(link, loaded)
        else:
            binding["source_identity_binding"] = None
            assert not _content_structural_proof_ok(link, loaded)
    (root / "domain_scope/verified_action_domain_decisions.jsonl").write_text("{}\n")
    with pytest.raises(graph.GraphMaterializationError):
        graph.materialize_content_query_graph(tmp_path / "tampered-graph", **kwargs)


def test_consumer_checks_asserting_version_for_composed_span_and_action_paths():
    from labor_law_rag.retrieval.graph import (
        _content_assertion_proof_ok,
        _content_semantic_source_proof_ok,
        _edge_link_error,
    )

    version = _version()
    nodes = _nodes()
    proof = version["source_content_verification"]
    nodes[("PROVISION_VERSION", "version:source")].update(
        text_raw=version["text_normalized"],
        source_content_verification=proof,
        provision_id="provision:source",
        artifact_id="artifact:1",
        artifact_locator=proof["source_locator"],
        source_content_hash=proof["source_content_sha256"],
    )
    nodes[("SOURCE_ARTIFACT", "artifact:1")]["sha256"] = "a" * 64
    for ident in ("version:old", "version:new", "version:new2"):
        nodes[("PROVISION_VERSION", ident)] = {
            "entity_type": "PROVISION_VERSION",
            "entity_id": ident,
            "provision_id": "provision:target",
        }
    action = _action() | {"artifact_locator": "$.data.documentContent.content.html_elements[2]"}
    edges, ledger = graph._content_action_edges(
        [action, action | {"creates_version_id": "version:new2"}],
        {version["version_id"]: version},
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
    )
    assert not ledger
    for edge in edges:
        assert _edge_link_error(edge, nodes) is None
        if edge["edge_type"] == "ASSERTED_BY":
            assert _content_assertion_proof_ok(edge, nodes)
        else:
            assert _content_semantic_source_proof_ok(edge, nodes)
            assert not _content_semantic_source_proof_ok(
                edge | {"source_span_text": "Sai nguồn"}, nodes
            )


def test_action_materializes_asserting_version_as_source_context_without_promoting_time():
    version = _version()
    nodes = _nodes()
    del nodes[("PROVISION_VERSION", version["version_id"])]
    edges, ledger = graph._content_action_edges(
        [_action()],
        {version["version_id"]: version},
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
    )
    assert not ledger
    source = nodes[("PROVISION_VERSION", version["version_id"])]
    assert source["source_content_verification"] == version["source_content_verification"]
    assert source["source_verification_status"] == "CANDIDATE_TRANSITION_UNRESOLVED"
    assert source["verification_status"] == "UNKNOWN"
    assert source["normative_graph_eligible"] is False
    assert any(
        edge["edge_type"] == "ASSERTED_BY" and edge["source_entity_id"] == version["version_id"]
        for edge in edges
    )


@pytest.mark.parametrize("mismatch", [False, True])
def test_corpus_source_proof_is_bound_to_version_without_promoting_status(tmp_path, mismatch):
    source = _version()
    unit = _unit(source)
    source.pop("source_content_verification")
    if mismatch:
        source["content_hash"] = "0" * 64
    versions = {source["version_id"]: source}
    if mismatch:
        with pytest.raises(graph.GraphMaterializationError, match="proof corpus khác version"):
            graph._bind_content_source_versions(
                versions, {source["version_id"]: unit}, {}, tmp_path / "unused", {}, []
            )
    else:
        graph._bind_content_source_versions(
            versions, {source["version_id"]: unit}, {}, tmp_path / "unused", {}, []
        )
        assert (
            versions[source["version_id"]]["source_content_verification"]
            == unit["source_content_verification"]
        )
        assert (
            versions[source["version_id"]]["verification_status"]
            == "CANDIDATE_TRANSITION_UNRESOLVED"
        )


def test_action_source_context_replays_assembled_structure_span(tmp_path):
    from collections import Counter
    from io import StringIO

    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.temporal.reconstruct import _write_structure_snapshot

    first = "Khoản 2. Người lao động được"
    second = "Sửa đổi thời hạn theo quy định."
    direct_content = first + " " + second
    direct_hash = hashlib.sha256(direct_content.encode()).hexdigest()
    locator_1 = "$.data.documentContent.content.html_elements[41]"
    locator_2 = "$.data.documentContent.content.html_elements[42]"
    structure_rows = [
        {
            "node_candidate_id": "candidate:article",
            "document_id": "document:source",
            "parent_node_candidate_id": None,
            "node_type": "ARTICLE",
            "label_raw": "1",
            "heading_text": "Điều 1.",
            "node_order": 1,
            "structure_path": ["ARTICLE:1"],
            "artifact_id": "artifact:1",
            "source_content_sha256": "b" * 64,
            "source_locator": "$.data.documentContent.content.html_elements[40]",
            "source_element_indexes": [40],
            "direct_content": "",
            "direct_content_element_indexes": [],
            "direct_content_segments": [],
        },
        {
            "node_candidate_id": "candidate:source",
            "document_id": "document:source",
            "parent_node_candidate_id": "candidate:article",
            "node_type": "CLAUSE",
            "label_raw": "2",
            "heading_text": "Khoản 2.",
            "node_order": 2,
            "structure_path": ["ARTICLE:1", "CLAUSE:2"],
            "artifact_id": "artifact:1",
            "source_content_sha256": "b" * 64,
            "source_locator": locator_1,
            "source_element_indexes": [40],
            "direct_content": direct_content,
            "direct_content_sha256": direct_hash,
            "direct_content_element_indexes": [41, 42],
            "direct_content_segments": [
                {
                    "element_index": 41,
                    "start": 0,
                    "end": len(first),
                    "locator": locator_1,
                    "source_start": 0,
                    "source_end": len(first),
                },
                {
                    "element_index": 42,
                    "start": len(first) + 1,
                    "end": len(direct_content),
                    "locator": locator_2,
                    "source_start": 0,
                    "source_end": len(second),
                },
            ],
        },
    ]
    structure_path = tmp_path / "structure_candidates.jsonl"
    structure_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in structure_rows),
        encoding="utf-8",
    )
    names = (
        "provision_identities.jsonl",
        "provision_versions.jsonl",
        "effectivity_intervals.jsonl",
    )
    output = {name: StringIO() for name in names}
    _write_structure_snapshot(output, Counter(), {}, structure_path)
    identities = {
        row["provision_id"]: row
        for row in map(json.loads, output[names[0]].getvalue().splitlines())
    }
    source_identity = next(
        row
        for row in identities.values()
        if row.get("source_node_candidate_id") == "candidate:source"
    )
    source_identity["temporal_evidence_role"] = "ACTION_SOURCE_CONTEXT"
    provision_id = source_identity["provision_id"]
    source_version_id = _stable_id("provision-version", provision_id, direct_hash)
    versions = {}
    action_start = direct_content.index("Sửa đổi")
    action = _action() | {
        "action_id": "action:assembled-source",
        "asserted_by_provision_id": provision_id,
        "artifact_locator": locator_2,
        "source_span_start": action_start,
        "source_span_end": action_start + len("Sửa đổi"),
        "source_span_text": "Sửa đổi",
        "source_content_hash": direct_hash,
        "creates_version_id": None,
        "ends_version_id": None,
    }

    graph._bind_content_source_versions(
        versions,
        {},
        identities,
        structure_path,
        {"artifact:1": {"sha256": "a" * 64}},
        [action],
    )

    source_version = versions[source_version_id]
    assert source_version["text_normalized"] == direct_content
    assert source_version["verification_status"] == "CANDIDATE_TRANSITION_UNRESOLVED"
    assert source_version["source_content_verification"]["verification_basis"] == (
        "VALIDATED_STRUCTURE_STAGE_BINDING"
    )
    assert source_version["source_content_verification"]["source_element_indexes"] == [41, 42]
    nodes = _nodes()
    edges, ledger = graph._content_action_edges(
        [action],
        versions,
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
        source_nodes={provision_id: structure_rows[1]},
    )
    assert not ledger
    affects = next(edge for edge in edges if edge["edge_type"] == "AFFECTS")
    assert affects["source_span_text"] == "Sửa đổi"
    assert affects["source_span_start"] == action_start
    assert affects["artifact_locator"] == locator_2
    assert affects["source_content_verification"]["source_element_indexes"] == [41, 42]
    assert source_version["verification_status"] == "CANDIDATE_TRANSITION_UNRESOLVED"


def test_graph_context_keeps_verified_reconstructed_unit_without_direct_source_proof():
    from labor_law_rag.retrieval.graph import (
        GraphStore,
        _content_node_reason,
        prepare_query_eligibility_context,
    )
    from tests.integration.test_query_eligibility import (
        _decision,
        _plan,
        _receipt,
    )
    from tests.integration.test_query_eligibility import (
        _unit as query_unit,
    )

    plan = _plan("2025-06-01")
    unit = query_unit("reconstructed", "2025-01-01", "2026-01-01")
    context = prepare_query_eligibility_context(
        plan,
        [unit],
        _receipt(plan, [unit], [_decision(plan, unit)]),
        snapshot_cutoff="2026-09-04",
        units_sha256="a" * 64,
    )
    assert unit["source_entity_id"] in context.eligible_entity_ids_by_issue["issue-1"]
    assert unit["source_entity_id"] not in context.source_proof_by_entity
    node = {"entity_type": "PROVISION_VERSION", "entity_id": unit["source_entity_id"]}
    assert (
        _content_node_reason(node, GraphStore({}, {}, {}, {}, {}), context, "issue-1")
        == "SOURCE_CONTENT_PROOF_MISSING"
    )


@pytest.mark.parametrize(
    "tamper",
    [
        None,
        "padding",
        "hyphen",
        "hyphen_no_space",
        "terminator",
        "suffix",
        "wrong_label",
        "text",
        "span",
        "creator",
        "artifact",
        "evidence",
    ],
)
def test_transition_assertion_requires_exact_creator_and_replacement_span(tamper):
    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.retrieval.graph import _content_assertion_proof_ok

    text = "Sửa đổi: Nội dung mới."
    if tamper == "padding":
        text += " "
    if tamper == "terminator":
        text += ";"
    if tamper in {"hyphen", "hyphen_no_space", "wrong_label"}:
        separator = " -" if tamper == "hyphen_no_space" else " - "
        text = f"Sửa đổi: 1{separator}Nội dung mới. "
    if tamper == "suffix":
        text += " Thêm nội dung ngoài span."
    source = _version(text)
    source["content_hash"] = hashlib.sha256(text.encode()).hexdigest()
    target_text = "Nội dung mới."
    target_hash = hashlib.sha256(target_text.encode()).hexdigest()
    target_id = _stable_id("provision-version", "provision:target", target_hash)
    action = _action() | {
        "creates_version_id": target_id,
        "source_action_candidate_id": "candidate:1",
    }
    nodes = _nodes()
    nodes[("PROVISION_VERSION", "version:source")].update(
        text_raw=text,
        provision_id="provision:source",
        artifact_id="artifact:1",
        artifact_locator=source["artifact_locator"],
        source_content_hash="b" * 64,
        source_content_verification=source["source_content_verification"],
    )
    nodes[("PROVISION_IDENTITY", "provision:source")]["source_structure_binding"] = {
        "node_candidate_id": "node:1",
        "document_id": "document:source",
        "artifact_id": "artifact:1",
        "source_content_sha256": source["source_content_verification"]["source_content_sha256"],
    }
    nodes[("SOURCE_ARTIFACT", "artifact:1")]["sha256"] = "a" * 64
    nodes[("PROVISION_VERSION", target_id)] = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": target_id,
        "provision_id": "provision:target",
        "text_raw": target_text,
        "source_verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
    }
    start = text.index(target_text)
    if tamper in {"hyphen", "hyphen_no_space", "wrong_label"}:
        start = text.index("1 -")
        nodes[("PROVISION_IDENTITY", "provision:target")].update(
            structural_type="CLAUSE", label="2" if tamper == "wrong_label" else "1"
        )
    structure = {
        "artifact_id": "artifact:1",
        "node_candidate_id": "node:1",
        "source_locator": source["artifact_locator"],
        "source_content_sha256": source["source_content_verification"]["source_content_sha256"],
        "direct_content": text,
        "direct_content_sha256": source["content_hash"],
        "direct_content_segments": [
            {
                "locator": source["artifact_locator"],
                "start": 0,
                "end": len(text),
                "source_start": 0,
                "source_end": len(text),
            }
        ],
    }
    target = {
        "version_id": target_id,
        "provision_id": "provision:target",
        "text_normalized": target_text,
        "content_hash": target_hash,
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT",
        "evidence": [
            {
                "artifact_id": "artifact:1",
                "source_action_candidate_id": "candidate:1",
                "source_node_candidate_id": "node:1",
                "artifact_locator": source["artifact_locator"],
                "replacement_span_start": start,
                "replacement_span_end": len(text),
            }
        ],
    }
    edges, ledger = graph._content_action_edges(
        [action],
        {source["version_id"]: source},
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
    )
    assert not ledger
    if tamper == "text":
        target["text_normalized"] += " sai"
    if tamper == "span":
        target["evidence"][0]["replacement_span_end"] -= 1
    if tamper == "creator":
        target["evidence"][0]["source_action_candidate_id"] = "other"
    if tamper == "artifact":
        target["evidence"][0]["artifact_id"] = "other"
    if tamper == "evidence":
        target["evidence"] = []
    assertions = graph._content_transition_assertions(
        {target_id: target, source["version_id"]: source},
        nodes,
        edges,
        {"provision:source": structure, "node:1": structure},
        "snapshot_2026-09-04",
    )
    assert bool(assertions) == (
        tamper in {None, "padding", "hyphen", "hyphen_no_space", "terminator"}
    )
    if assertions:
        by_edge = {e["edge_id"]: e for e in edges + assertions}
        assert _content_assertion_proof_ok(assertions[0], nodes, by_edge)
        changed = dict(by_edge)
        changed.pop(
            nodes[("PROVISION_VERSION", target_id)]["source_content_verification"][
                "creator_edge_id"
            ]
        )
        assert not _content_assertion_proof_ok(assertions[0], nodes, changed)


@pytest.mark.parametrize("duplicate_target_in_source_version", [False, True])
def test_transition_assertion_binds_unique_text_when_full_direct_segment_is_composed(
    duplicate_target_in_source_version,
):
    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.retrieval.graph import _content_assertion_proof_ok

    target_text = "Nội dung mới."
    target_hash = hashlib.sha256(target_text.encode()).hexdigest()
    target_id = _stable_id("provision-version", "provision:target", target_hash)
    source_text = "Sửa đổi: 1 - Nội dung mới."
    if duplicate_target_in_source_version:
        source_text += " Nội dung mới."
    source_version = _version(source_text)
    source_version["content_hash"] = hashlib.sha256(source_text.encode()).hexdigest()
    source_version["source_content_verification"]["version_content_sha256"] = source_version[
        "content_hash"
    ]
    source_version["text_raw"] = source_text

    direct = "Sửa đổi: phần dẫn riêng. 1 - Nội dung mới. phần tiếp theo."
    direct_hash = hashlib.sha256(direct.encode()).hexdigest()
    locator = source_version["artifact_locator"]
    structure = {
        "artifact_id": "artifact:1",
        "node_candidate_id": "node:1",
        "source_locator": locator,
        "source_content_sha256": source_version["source_content_verification"][
            "source_content_sha256"
        ],
        "direct_content": direct,
        "direct_content_sha256": direct_hash,
        "direct_content_segments": [
            {
                "locator": locator,
                "start": 0,
                "end": 7,
                "source_start": 0,
                "source_end": 7,
            },
            {
                "locator": locator,
                "start": 7,
                "end": len(direct),
                "source_start": 7,
                "source_end": len(direct),
            },
        ],
    }
    action = _action() | {
        "creates_version_id": target_id,
        "source_action_candidate_id": "candidate:1",
        "source_content_hash": direct_hash,
        "source_span_segments": [
            {
                "locator": locator,
                "start": 0,
                "end": 7,
                "source_start": 0,
                "source_end": 7,
            }
        ],
    }
    nodes = _nodes()
    nodes[("PROVISION_VERSION", source_version["version_id"])].update(
        provision_id=source_version["provision_id"],
        text_raw=source_text,
        content_hash=source_version["content_hash"],
        source_verification_status=source_version["verification_status"],
        artifact_id=source_version["artifact_id"],
        artifact_locator=source_version["artifact_locator"],
        source_content_hash=source_version["source_content_sha256"],
        source_content_verification=source_version["source_content_verification"],
    )
    nodes[("PROVISION_IDENTITY", "provision:source")]["source_structure_binding"] = {
        "node_candidate_id": "node:1",
        "document_id": "document:source",
        "artifact_id": "artifact:1",
        "source_content_sha256": source_version["source_content_verification"][
            "source_content_sha256"
        ],
    }
    nodes[("SOURCE_ARTIFACT", "artifact:1")]["sha256"] = "a" * 64
    nodes[("PROVISION_IDENTITY", "provision:target")].update(structural_type="CLAUSE", label="1")
    nodes[("PROVISION_VERSION", target_id)] = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": target_id,
        "provision_id": "provision:target",
        "text_raw": target_text,
        "content_hash": target_hash,
        "source_verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
    }
    action_edges, action_ledger = graph._content_action_edges(
        [action],
        {source_version["version_id"]: source_version},
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
        source_nodes={"provision:source": structure},
    )
    assert not action_ledger
    replacement_start = direct.index("1 - Nội dung mới.")
    replacement_end = replacement_start + len("1 - Nội dung mới.")
    target = {
        "version_id": target_id,
        "provision_id": "provision:target",
        "text_normalized": target_text,
        "content_hash": target_hash,
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT",
        "evidence": [
            {
                "artifact_id": "artifact:1",
                "artifact_locator": locator,
                "source_action_candidate_id": "candidate:1",
                "source_node_candidate_id": "node:1",
                "source_content_sha256": structure["source_content_sha256"],
                "replacement_span_start": replacement_start,
                "replacement_span_end": replacement_end,
            }
        ],
    }
    assertions = graph._content_transition_assertions(
        {source_version["version_id"]: source_version, target_id: target},
        nodes,
        action_edges,
        {"provision:source": structure, "node:1": structure},
        "snapshot_2026-09-04",
    )
    assert bool(assertions) is (not duplicate_target_in_source_version)
    if assertions:
        proof = assertions[0]["source_content_verification"]
        assert proof["source_span_mapping_basis"] == "UNIQUE_SOURCE_VERSION_TEXT_SPAN"
        assert proof["source_span_segments"][0]["locator"] == locator
        by_edge = {edge["edge_id"]: edge for edge in action_edges + assertions}
        assert _content_assertion_proof_ok(assertions[0], nodes, by_edge)


def test_transition_assertion_binds_child_span_through_verified_source_composition():
    import copy

    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.retrieval.graph import _content_assertion_proof_ok

    target_text = "Nội dung mới."
    target_hash = hashlib.sha256(target_text.encode()).hexdigest()
    target_id = _stable_id("provision-version", "provision:target", target_hash)
    parent_text = "Sửa đổi Điều 1 như sau:"
    child_text = "1 - Nội dung mới."
    source_text = f"{parent_text} {child_text}"
    parent_locator = "$.data.documentContent.content.html_elements[1]"
    child_locator = "$.data.documentContent.content.html_elements[2]"
    source_version = _version(source_text)
    source_hash = source_version["source_content_verification"]["source_content_sha256"]
    source_version.update(
        content_hash=hashlib.sha256(source_text.encode()).hexdigest(),
        text_raw=source_text,
        artifact_locator=parent_locator,
    )
    source_version["source_content_verification"].update(
        source_locator=parent_locator,
        source_element_indexes=[1, 2],
        version_content_sha256=source_version["content_hash"],
    )
    parent = {
        "artifact_id": "artifact:1",
        "document_id": "document:source",
        "node_candidate_id": "node:parent",
        "source_locator": parent_locator,
        "source_content_sha256": source_hash,
        "direct_content": parent_text,
        "direct_content_sha256": hashlib.sha256(parent_text.encode()).hexdigest(),
        "direct_content_segments": [
            {
                "locator": parent_locator,
                "start": 0,
                "end": len(parent_text),
                "source_start": 0,
                "source_end": len(parent_text),
            }
        ],
    }
    child = {
        "artifact_id": "artifact:1",
        "document_id": "document:source",
        "node_candidate_id": "node:child",
        "parent_node_candidate_id": "node:parent",
        "source_locator": child_locator,
        "source_content_sha256": source_hash,
        "direct_content": child_text,
        "direct_content_sha256": hashlib.sha256(child_text.encode()).hexdigest(),
        "direct_content_segments": [
            {
                "locator": child_locator,
                "start": 0,
                "end": len(child_text),
                "source_start": 0,
                "source_end": len(child_text),
            }
        ],
    }
    nodes = _nodes()
    nodes[("SOURCE_ARTIFACT", "artifact:1")]["sha256"] = "a" * 64
    nodes[("PROVISION_VERSION", "version:source")].update(
        provision_id="provision:source",
        text_raw=source_text,
        content_hash=source_version["content_hash"],
        source_verification_status=source_version["verification_status"],
        artifact_id="artifact:1",
        artifact_locator=parent_locator,
        source_content_hash=source_hash,
        source_content_verification=source_version["source_content_verification"],
    )
    nodes[("PROVISION_IDENTITY", "provision:source")]["source_structure_binding"] = {
        "node_candidate_id": "node:parent",
        "document_id": "document:source",
        "artifact_id": "artifact:1",
        "source_content_sha256": source_hash,
    }
    nodes[("PROVISION_IDENTITY", "provision:source-child")] = {
        "entity_type": "PROVISION_IDENTITY",
        "entity_id": "provision:source-child",
        "source_structure_binding": {
            "node_candidate_id": "node:child",
            "parent_node_candidate_id": "node:parent",
            "document_id": "document:source",
            "artifact_id": "artifact:1",
            "source_content_sha256": source_hash,
        },
    }
    nodes[("PROVISION_IDENTITY", "provision:target")].update(structural_type="CLAUSE", label="1")
    nodes[("PROVISION_VERSION", target_id)] = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": target_id,
        "provision_id": "provision:target",
        "text_raw": target_text,
        "content_hash": target_hash,
        "source_verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
    }
    action = _action() | {
        "creates_version_id": target_id,
        "source_action_candidate_id": "candidate:1",
    }
    action_edges, action_ledger = graph._content_action_edges(
        [action],
        {source_version["version_id"]: source_version},
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
        source_nodes={"provision:source": parent},
    )
    assert not action_ledger
    target = {
        "version_id": target_id,
        "provision_id": "provision:target",
        "text_normalized": target_text,
        "content_hash": target_hash,
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "version_kind": "AMENDING_SOURCE_FULL_REPLACEMENT",
        "evidence": [
            {
                "artifact_id": "artifact:1",
                "artifact_locator": child_locator,
                "source_action_candidate_id": "candidate:1",
                "source_node_candidate_id": "node:child",
                "source_content_sha256": source_hash,
                "replacement_span_start": child_text.index(target_text),
                "replacement_span_end": len(child_text),
                "assembled_child_count": 1,
            }
        ],
    }
    assertions = graph._content_transition_assertions(
        {source_version["version_id"]: source_version, target_id: target},
        nodes,
        action_edges,
        {"provision:source": parent, "node:parent": parent, "node:child": child},
        "snapshot_2026-09-04",
    )
    assert len(assertions) == 1
    proof = assertions[0]["source_content_verification"]
    assert proof["replacement_source_binding"]["source_node_candidate_id"] == "node:child"
    assert proof["source_span_segments"][0]["locator"] == child_locator
    edges = {edge["edge_id"]: edge for edge in action_edges + assertions}
    assert _content_assertion_proof_ok(assertions[0], nodes, edges)

    invalid_nodes = copy.deepcopy(nodes)
    invalid_proof = copy.deepcopy(proof)
    invalid_proof["replacement_source_binding"]["artifact_locator"] = (
        "$.data.documentContent.content.html_elements[9]"
    )
    invalid_nodes[("PROVISION_VERSION", target_id)]["source_content_verification"] = invalid_proof
    invalid_edge = copy.deepcopy(assertions[0])
    invalid_edge["source_content_verification"] = invalid_proof
    invalid_edges = dict(edges)
    invalid_edges[invalid_edge["edge_id"]] = invalid_edge
    assert not _content_assertion_proof_ok(invalid_edge, invalid_nodes, invalid_edges)


@pytest.mark.parametrize(
    "mutation", ["span", "content", "creator", "source_hash", "action_status", "candidate"]
)
def test_transition_assertion_consumer_rejects_tampered_proof(mutation, monkeypatch):
    from labor_law_rag.retrieval import graph as consumer

    original = consumer._content_assertion_proof_ok
    calls = []

    def check(edge, nodes, edges=None):
        result = original(edge, nodes, edges)
        if result and edges is not None and edge["source_entity_type"] == "PROVISION_VERSION":
            import copy

            altered = copy.deepcopy(nodes)
            target = altered[("PROVISION_VERSION", edge["source_entity_id"])]
            proof = target["source_content_verification"]
            creator = edges[proof["creator_edge_id"]]
            if mutation == "span":
                proof["source_span_start"] += 1
            if mutation == "content":
                target["text_raw"] += " sai"
            if mutation == "creator":
                proof["creator_edge_id"] = "missing"
            if mutation == "source_hash":
                proof["source_content_sha256"] = "0" * 64
            if mutation == "action_status":
                altered[("LEGISLATIVE_ACTION", creator["source_entity_id"])][
                    "verification_status"
                ] = "UNKNOWN"
            if mutation == "candidate":
                proof["replacement_source_binding"]["source_action_candidate_id"] = "other"
            altered_edge = copy.deepcopy(edge)
            altered_edge["source_content_verification"] = proof
            assert not original(altered_edge, altered, edges)
            calls.append(True)
        return result

    monkeypatch.setattr(consumer, "_content_assertion_proof_ok", check)
    test_transition_assertion_requires_exact_creator_and_replacement_span(None)
    assert calls


def test_transition_source_proof_does_not_replace_temporal_eligibility(monkeypatch):
    from labor_law_rag.retrieval import graph as consumer
    from tests.integration.test_query_eligibility import _decision, _plan, _receipt, _unit

    original = consumer._content_assertion_proof_ok
    calls = []

    def check(edge, nodes, edges=None):
        result = original(edge, nodes, edges)
        if result and edges is not None and edge["source_entity_type"] == "PROVISION_VERSION":
            node = nodes[("PROVISION_VERSION", edge["source_entity_id"])]
            unit = _unit(
                node["entity_id"],
                "2025-01-01",
                "2026-01-01",
                status="VERIFIED_LEGISLATIVE_TRANSITION",
            )
            unit.update(text_raw=node["text_raw"], content_hash=node["content_hash"])
            unit["provenance"].update(artifact_id=node["artifact_id"], artifact_sha256="a" * 64)
            node["retrieval_content_hash"] = node["content_hash"]
            plan = _plan("2025-06-01")
            store = consumer.GraphStore({}, nodes, edges, {}, {})
            context = consumer.prepare_query_eligibility_context(
                plan,
                [unit],
                _receipt(plan, [unit], [_decision(plan, unit)]),
                snapshot_cutoff="2026-09-04",
                units_sha256="a" * 64,
            )
            assert consumer._content_node_reason(node, store, context, "issue-1") is None
            assert consumer._content_unit_reason(unit, store, context, "issue-1") is None
            unknown = consumer.prepare_query_eligibility_context(
                plan, [unit], None, snapshot_cutoff="2026-09-04", units_sha256="a" * 64
            )
            assert (
                consumer._content_node_reason(node, store, unknown, "issue-1")
                == "UNKNOWN_APPLICABILITY"
            )
            calls.append(True)
        return result

    monkeypatch.setattr(consumer, "_content_assertion_proof_ok", check)
    test_transition_assertion_requires_exact_creator_and_replacement_span(None)
    assert calls


def test_added_identity_outside_graph_scope_does_not_create_blocker():
    versions = {
        "version:outside": {
            "version_id": "version:outside",
            "provision_id": "provision:outside",
            "version_kind": "ADDING_SOURCE_NEW_PROVISION",
        }
    }
    edges, ledger = graph._content_added_identity_edges(versions, {}, [], "snapshot_2026-09-04")
    assert edges == [] and ledger == []


@pytest.mark.parametrize(
    "tamper",
    [
        None,
        "duplicate_old",
        "missing_base_proof",
        "wrong_base_hash",
        "wrong_instruction",
        "wrong_predecessor",
        "two_actions",
    ],
)
def test_text_replacement_assertion_requires_both_base_and_source_instruction(tamper):
    from labor_law_rag.parsing.vbpl import _stable_id
    from labor_law_rag.retrieval.graph import _content_assertion_proof_ok
    from labor_law_rag.temporal.transitions import _text_replacement_instruction

    source_text = 'Sửa đổi khoản 3 Điều 14 như sau: Thay thế cụm từ "cũ" bằng cụm từ "mới".'
    source = _version(source_text)
    instruction = _text_replacement_instruction(source_text)
    assert instruction is not None
    previous_text = "Nội dung cũ được giữ lại."
    target_text = "Nội dung mới được giữ lại."
    if tamper == "duplicate_old":
        previous_text += " Nội dung cũ khác."
    previous = _version(previous_text) | {
        "version_id": "version:old",
        "provision_id": "provision:target",
    }
    digest = hashlib.sha256(target_text.encode()).hexdigest()
    target_id = _stable_id("provision-version", "provision:target", digest)
    nodes = _nodes()
    for version in (source, previous):
        nodes[("PROVISION_VERSION", version["version_id"])].update(
            text_raw=version["text_normalized"],
            provision_id=version["provision_id"],
            artifact_id=version["artifact_id"],
            artifact_locator=version["artifact_locator"],
            source_content_hash=version["source_content_sha256"],
            source_content_verification=version["source_content_verification"],
        )
    nodes[("PROVISION_IDENTITY", "provision:source")]["source_structure_binding"] = {
        "node_candidate_id": "node:1",
        "document_id": "document:source",
        "artifact_id": "artifact:1",
        "source_content_sha256": "b" * 64,
    }
    nodes[("SOURCE_ARTIFACT", "artifact:1")]["sha256"] = "a" * 64
    nodes[("PROVISION_VERSION", target_id)] = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": target_id,
        "provision_id": "provision:target",
        "text_raw": target_text,
        "source_verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
    }
    evidence = {
        "artifact_id": "artifact:1",
        "source_action_candidate_id": "candidate:1",
        "source_node_candidate_id": "node:1",
        "artifact_locator": source["artifact_locator"],
        "replacement_span_start": instruction["source_span_start"],
        "replacement_span_end": instruction["source_span_end"],
        "text_replacement_instruction": instruction,
        "predecessor_version_id": previous["version_id"],
        "predecessor_content_hash": previous["content_hash"],
    }
    target = {
        "version_id": target_id,
        "provision_id": "provision:target",
        "text_normalized": target_text,
        "content_hash": digest,
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_transition_eligible": True,
        "version_kind": "AMENDING_SOURCE_TEXT_REPLACEMENT",
        "evidence": [evidence],
    }
    structure = {
        "artifact_id": "artifact:1",
        "node_candidate_id": "node:1",
        "source_locator": source["artifact_locator"],
        "source_content_sha256": "b" * 64,
        "direct_content": source_text,
        "direct_content_sha256": source["content_hash"],
        "direct_content_segments": [
            {
                "locator": source["artifact_locator"],
                "start": 0,
                "end": len(source_text),
                "source_start": 0,
                "source_end": len(source_text),
            }
        ],
    }
    action = _action() | {
        "creates_version_id": target_id,
        "source_action_candidate_id": "candidate:1",
    }
    versions = {target_id: target, source["version_id"]: source, previous["version_id"]: previous}
    actions = [action]
    source_nodes = {"provision:source": structure, "node:1": structure}
    final_id: str | None = None
    if tamper == "two_actions":
        source2_text = (
            'Sửa đổi khoản 3 Điều 14 như sau: Thay thế cụm từ "mới" bằng cụm từ "mới nhất".'
        )
        source2: dict[str, Any] = _version(source2_text) | {
            "version_id": "source:2",
            "provision_id": "provision:source2",
        }
        locator2 = "$.data.documentContent.content.html_elements[2]"
        source2["artifact_locator"] = locator2
        source2["source_content_verification"]["source_locator"] = locator2
        instruction2 = _text_replacement_instruction(source2_text)
        assert instruction2 is not None
        final_text = "Nội dung mới nhất được giữ lại."
        final_hash = hashlib.sha256(final_text.encode()).hexdigest()
        final_id = _stable_id("provision-version", "provision:target", final_hash)
        final_evidence = evidence | {
            "source_action_candidate_id": "candidate:2",
            "source_node_candidate_id": "node:2",
            "artifact_locator": locator2,
            "text_replacement_instruction": instruction2,
            "replacement_span_start": instruction2["source_span_start"],
            "replacement_span_end": instruction2["source_span_end"],
            "predecessor_version_id": target_id,
            "predecessor_content_hash": digest,
        }
        versions[final_id] = target | {
            "version_id": final_id,
            "text_normalized": final_text,
            "content_hash": final_hash,
            "evidence": [final_evidence],
        }
        versions[source2["version_id"]] = source2
        nodes[("PROVISION_VERSION", final_id)] = nodes[("PROVISION_VERSION", target_id)] | {
            "entity_id": final_id,
            "text_raw": final_text,
        }
        nodes[("PROVISION_VERSION", source2["version_id"])] = nodes[
            ("PROVISION_VERSION", source["version_id"])
        ] | {
            "entity_id": source2["version_id"],
            "provision_id": source2["provision_id"],
            "text_raw": source2_text,
            "artifact_locator": locator2,
            "source_content_verification": source2["source_content_verification"],
        }
        nodes[("PROVISION_IDENTITY", source2["provision_id"])] = {
            "entity_type": "PROVISION_IDENTITY",
            "entity_id": source2["provision_id"],
            "source_structure_binding": nodes[("PROVISION_IDENTITY", "provision:source")][
                "source_structure_binding"
            ]
            | {"node_candidate_id": "node:2"},
        }
        structure2 = structure | {
            "node_candidate_id": "node:2",
            "source_locator": locator2,
            "direct_content": source2_text,
            "direct_content_sha256": source2["content_hash"],
            "direct_content_segments": [
                {
                    "locator": locator2,
                    "start": 0,
                    "end": len(source2_text),
                    "source_start": 0,
                    "source_end": len(source2_text),
                }
            ],
        }
        source_nodes.update({source2["provision_id"]: structure2, "node:2": structure2})
        actions.insert(
            0,
            action
            | {
                "action_id": "action:2",
                "source_action_candidate_id": "candidate:2",
                "asserted_by_provision_id": source2["provision_id"],
                "artifact_locator": locator2,
                "creates_version_id": final_id,
                "ends_version_id": target_id,
                "effective_date": "2025-02-01",
            },
        )
    edges, ledger = graph._content_action_edges(
        actions,
        versions,
        nodes,
        {"artifact:1": {"sha256": "a" * 64}},
        "snapshot_2026-09-04",
    )
    assert not ledger
    if tamper == "missing_base_proof":
        nodes[("PROVISION_VERSION", "version:old")].pop("source_content_verification")
    if tamper == "wrong_base_hash":
        evidence["predecessor_content_hash"] = "0" * 64
    if tamper == "wrong_instruction":
        evidence["text_replacement_instruction"] = instruction | {"new_text": "khác"}
    if tamper == "wrong_predecessor":
        evidence["predecessor_version_id"] = "version:source"
    assertions = graph._content_transition_assertions(
        versions,
        nodes,
        edges,
        source_nodes,
        "snapshot_2026-09-04",
    )
    assert bool(assertions) == (tamper in {None, "two_actions"})
    if tamper == "two_actions":
        assert final_id is not None
        assert {row["source_entity_id"] for row in assertions} == {target_id, final_id}
    if assertions:
        assert all(
            _content_assertion_proof_ok(
                row, nodes, {edge["edge_id"]: edge for edge in edges + assertions}
            )
            for row in assertions
        )
