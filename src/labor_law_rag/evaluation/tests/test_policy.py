"""Proposal A.6 endpoint policies and bounded traversal scenarios."""

from __future__ import annotations

import copy
import json

import pytest

from labor_law_rag.evaluation.adapters import FixtureInputAdapter
from labor_law_rag.evaluation.fixture_builder import build
from labor_law_rag.retrieval.evidence import build_packet
from labor_law_rag.retrieval.graph import (
    GraphInputError,
    GraphStore,
    expand_from_seeds,
    validate_endpoint_links,
)


def _fixture(tmp_path):
    root = tmp_path / "inputs"
    build(root)
    graph = GraphStore.load(root)
    case = json.loads((root / "cases.jsonl").read_text(encoding="utf-8").splitlines()[0])
    units = [
        json.loads(line) for line in (root / "units.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    query, seeds, registry = FixtureInputAdapter().adapt_case(case, units, graph.manifest)
    return graph, case, query, seeds, registry


def _edge(kind, source_type, source_id, target_type, target_id, **extra):
    edge = {
        "edge_id": f"fixture:test:{kind}",
        "edge_type": kind,
        "source_entity_type": source_type,
        "source_entity_id": source_id,
        "target_entity_type": target_type,
        "target_entity_id": target_id,
        "artifact_id": "fixture:artifact",
        "artifact_locator": "fixture:line:1",
        "source_span_start": 0,
        "source_span_end": 12,
        "source_span_text": "SYNTHETIC TXT",
        "source_content_hash": "fixture:source-hash",
        "source_version_binding_status": "BOUND"
        if source_type == "PROVISION_VERSION"
        else "NOT_APPLICABLE",
        "source_version_id": source_id if source_type == "PROVISION_VERSION" else None,
    }
    edge.update(extra)
    return edge


def test_all_thirteen_endpoint_families_have_a_valid_fixture(tmp_path):
    graph, *_ = _fixture(tmp_path)
    nodes = copy.deepcopy(list(graph.nodes.values()))
    nodes.extend(
        [
            {"entity_type": "DOCUMENT", "entity_id": "fixture:doc2"},
            {
                "entity_type": "PROVISION_IDENTITY",
                "entity_id": "fixture:child",
                "document_id": "fixture:doc",
                "parent_id": "fixture:rule",
            },
            {
                "entity_type": "PROVISION_VERSION",
                "entity_id": "fixture:v_old",
                "provision_id": "fixture:rule",
            },
        ]
    )
    action = next(row for row in nodes if row["entity_id"] == "fixture:action")
    action["ends_version_id"] = "fixture:v_old"
    edges = list(graph.edges.values())
    edges.extend(
        [
            _edge(
                "STRUCTURAL_PARENT",
                "PROVISION_IDENTITY",
                "fixture:child",
                "PROVISION_IDENTITY",
                "fixture:rule",
            ),
            _edge(
                "ENDS_VERSION",
                "LEGISLATIVE_ACTION",
                "fixture:action",
                "PROVISION_VERSION",
                "fixture:v_old",
            ),
            _edge(
                "VERSION_SUCCESSION",
                "PROVISION_VERSION",
                "fixture:v_old",
                "PROVISION_VERSION",
                "fixture:v_rule",
                derived_from_action_id="fixture:action",
            ),
            _edge(
                "REFERENCES",
                "PROVISION_VERSION",
                "fixture:v_rule",
                "DOCUMENT",
                "fixture:doc2",
                reference_text="fixture reference",
                reference_kind="DOCUMENT",
            ),
            _edge(
                "DEFINES_OR_EXPLAINS",
                "PROVISION_VERSION",
                "fixture:v_guide",
                "PROVISION_VERSION",
                "fixture:v_rule",
                defined_term="fixture term",
                definition_scope="fixture scope",
            ),
            _edge(
                "LEGAL_BASIS",
                "DOCUMENT",
                "fixture:doc",
                "DOCUMENT",
                "fixture:doc2",
                basis_kind="fixture basis",
            ),
            _edge(
                "CONSOLIDATES",
                "DOCUMENT",
                "fixture:doc2",
                "DOCUMENT",
                "fixture:doc",
                consolidation_role="fixture consolidation",
                incorporated_until="2024-01-01",
            ),
        ]
    )
    assert len({edge["edge_type"] for edge in edges}) == 13
    validate_endpoint_links(nodes, edges)
    bad = copy.deepcopy(edges)
    next(row for row in bad if row["edge_type"] == "VERSION_SUCCESSION")[
        "derived_from_action_id"
    ] = "fixture:missing"
    with pytest.raises(GraphInputError, match="UNPROVEN_SUCCESSION"):
        validate_endpoint_links(nodes, bad)


def test_multiedge_cycle_and_budgets(tmp_path):
    graph, case, query, seeds, registry = _fixture(tmp_path)
    guidance = copy.deepcopy(graph.edges["fixture:e_guidance"])
    guidance["edge_id"] = "fixture:e_guidance_alternative"
    graph.edges[guidance["edge_id"]] = guidance
    # GraphStore is frozen but its indexed maps are mutable. This adds one parallel edge.
    graph.incoming[("PROVISION_VERSION", "fixture:v_rule")] = tuple(
        sorted((*graph.incoming[("PROVISION_VERSION", "fixture:v_rule")], guidance["edge_id"]))
    )
    result = expand_from_seeds(graph, registry, query, seeds, case["config"])
    direct_guidance = [
        path
        for path in result["paths"]
        if len(path["steps"]) == 1 and path["steps"][0]["edge_type"] == "DETAILS_OR_GUIDES"
    ]
    assert {path["steps"][0]["edge_id"] for path in direct_guidance} == {
        "fixture:e_guidance",
        "fixture:e_guidance_alternative",
    }
    assert any(row["reason_code"] == "CYCLE_PREVENTED" for row in result["decisions"])
    bounded = expand_from_seeds(
        graph, registry, query, seeds, {**case["config"], "candidate_budget": 1}
    )
    assert len(bounded["candidates"]) == 1
    assert any(row["reason_code"] == "BUDGET_EXCEEDED" for row in bounded["decisions"])


def test_required_role_missing_and_half_open_end(tmp_path):
    graph, case, query, seeds, registry = _fixture(tmp_path)
    query["required_evidence_roles"].append("TRANSITION_RULE")
    packet = build_packet(
        graph, registry, query, expand_from_seeds(graph, registry, query, seeds, case["config"])
    )
    assert packet["status"] == "INCOMPLETE"
    assert "TRANSITION_RULE" in packet["missing_roles"]
    query["required_evidence_roles"].remove("TRANSITION_RULE")
    for unit in registry.values():
        interval = unit["temporal"]["legal_interval"]
        interval["valid_to"] = "2025-01-01"
        interval["end_bound_state"] = "KNOWN"
    query["legal_as_of"] = "2025-01-01"
    result = expand_from_seeds(graph, registry, query, seeds, case["config"])
    assert not result["candidates"]
    assert any(row["reason_code"] == "OUTSIDE_INTERVAL" for row in result["decisions"])


def test_built_malformed_snapshot_is_rejected(tmp_path):
    root = tmp_path / "inputs"
    build(root)
    with pytest.raises(GraphInputError, match="ENDPOINT_LINK_MISMATCH"):
        GraphStore.load(root / "malformed" / "wrong_has_version")
