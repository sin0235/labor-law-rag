"""Behavioral checks for M1 contracts, independent of corpus/model services."""

from __future__ import annotations

import copy
import hashlib
import json

import pytest

from labor_law_rag.evaluation.adapters import RetrievalInputAdapter
from labor_law_rag.evaluation.fixture_builder import build
from labor_law_rag.evaluation.metrics import summarize
from labor_law_rag.evaluation.runner import run_fixture
from labor_law_rag.retrieval.evidence import build_packet, validate_packet
from labor_law_rag.retrieval.graph import (
    GraphInputError,
    GraphStore,
    expand_from_seeds,
    runtime_gate,
)


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def fixture(tmp_path):
    root = tmp_path / "inputs"
    build(root)
    return root


def mutate_graph(root, mutation):
    path = root / "graph_edges.jsonl"
    edges = rows(path)
    mutation(edges)
    content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in edges).encode("utf-8")
    path.write_bytes(content)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["output_sha256"][path.name] = hashlib.sha256(content).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def test_builder_locked_and_runner(tmp_path):
    root = fixture(tmp_path)
    first_hash = hashlib.sha256((root / "expected.jsonl").read_bytes()).hexdigest()
    build(root)
    assert hashlib.sha256((root / "expected.jsonl").read_bytes()).hexdigest() == first_hash
    run_dir, result = run_fixture(root, tmp_path / "runs")
    assert result["status"] == "SUCCEEDED"
    assert result["summary"]["outcomes"] == {
        "PASS": 1,
        "FAIL": 0,
        "ERROR": 0,
        "SKIPPED_UNSUPPORTED": 1,
    }
    assert (run_dir / "run.json").is_file()


@pytest.mark.parametrize(
    "kind,change,reason",
    [
        (
            "HAS_VERSION",
            lambda edge: edge.update(source_entity_id="fixture:guide"),
            "ENDPOINT_LINK_MISMATCH",
        ),
        (
            "CREATES_VERSION",
            lambda edge: edge.update(target_entity_id="fixture:v_guide"),
            "ENDPOINT_LINK_MISMATCH",
        ),
        (
            "DETAILS_OR_GUIDES",
            lambda edge: edge.update(source_entity_type="DOCUMENT", source_entity_id="fixture:doc"),
            "INVALID_ENDPOINT_TYPE",
        ),
        ("DETAILS_OR_GUIDES", lambda edge: edge.update(source_span_start=12), "INVALID_GRAPH"),
    ],
)
def test_loader_rejects_malformed_snapshot(tmp_path, kind, change, reason):
    root = fixture(tmp_path)

    def apply(edges):
        change(next(edge for edge in edges if edge["edge_type"] == kind))

    mutate_graph(root, apply)
    with pytest.raises(GraphInputError) as error:
        GraphStore.load(root)
    assert error.value.reason_code == reason


def test_runtime_gate_is_separate_from_loader(tmp_path):
    graph = GraphStore.load(fixture(tmp_path))
    query = rows(tmp_path / "inputs" / "cases.jsonl")[0]["query"]
    edge = copy.deepcopy(graph.edges["fixture:e_guidance"])
    edge["verification_status"] = "CANDIDATE"
    assert runtime_gate(edge, graph, query) == "UNVERIFIED_EDGE"
    edge["verification_status"] = "VERIFIED"
    edge["normative_graph_eligible"] = False
    assert runtime_gate(edge, graph, query) == "EDGE_NOT_ELIGIBLE"
    edge["normative_graph_eligible"] = True
    edge["source_version_binding_status"] = "UNRESOLVED"
    assert runtime_gate(edge, graph, query) == "UNRESOLVED_SOURCE_BINDING"


def test_adapter_fused_hit_and_type_collision(tmp_path):
    root = fixture(tmp_path)
    graph = GraphStore.load(root)
    case = rows(root / "cases.jsonl")[0]
    units = rows(root / "units.jsonl")
    hit = {
        "source_entity_id": "fixture:v_rule",
        "rank": 1,
        "score": 0.3,
        "channel_hits": {"exact": {"unit_id": "fixture:u_rule", "rank": 1}},
    }
    query, seeds, registry = RetrievalInputAdapter().adapt(
        case["query"], [hit], units, graph.manifest
    )
    assert seeds[0]["source_entity_type"] == "PROVISION_VERSION"
    assert seeds[0]["unit_ids"] == ["fixture:u_rule"]
    bad = copy.deepcopy(units[0])
    bad["unit_id"] = "fixture:u_collision"
    bad["source_entity_type"] = "RELATION"
    with pytest.raises(GraphInputError, match="UNIT_ENTITY_MISMATCH"):
        RetrievalInputAdapter().adapt(
            query,
            [{**hit, "unit_ids": ["fixture:u_rule", "fixture:u_collision"]}],
            [*units, bad],
            graph.manifest,
        )
    assert registry["fixture:u_rule"]["source_entity_id"] == "fixture:v_rule"


def test_relation_seed_needs_explicit_matching_lineage(tmp_path):
    root = fixture(tmp_path)
    graph = GraphStore.load(root)
    case = rows(root / "cases.jsonl")[0]
    edge = graph.edges["fixture:e_guidance"]
    relation = {
        "unit_id": "fixture:u_relation",
        "snapshot_cutoff": graph.manifest["snapshot_cutoff"],
        "source_entity_type": "RELATION",
        "source_entity_id": "fixture:relation",
        "unit_type": "RELATION_SUMMARY",
        "content_hash": "fixture:unit-hash",
        "text_raw": "Synthetic relation",
        "normative_retrieval_eligible": True,
        "provenance": {
            "artifact_id": edge["artifact_id"],
            "artifact_locator": edge["artifact_locator"],
            "source_content_hash": edge["source_content_hash"],
            "source_span": {
                "start": edge["source_span_start"],
                "end": edge["source_span_end"],
                "text": edge["source_span_text"],
            },
        },
    }
    units = [*rows(root / "units.jsonl"), relation]
    hit = {
        "unit_id": relation["unit_id"],
        "source_entity_id": relation["source_entity_id"],
        "rank": 1,
        "score": 0.8,
    }
    mapping = {
        "fixture:relation": {
            "edge_id": edge["edge_id"],
            "snapshot_id": graph.manifest["graph_snapshot_id"],
            "lineage_hash": relation["content_hash"],
        }
    }
    with pytest.raises(GraphInputError, match="UNRESOLVED_RELATION_MAPPING"):
        RetrievalInputAdapter().adapt(case["query"], [hit], units, graph.manifest)
    query, seeds, registry = RetrievalInputAdapter().adapt(
        case["query"], [hit], units, graph.manifest, mapping
    )
    result = expand_from_seeds(graph, registry, query, seeds, case["config"])
    assert result["candidates"][0]["entity_id"] == "fixture:v_guide"
    assert all("fixture:u_relation" not in row["unit_ids"] for row in result["candidates"])


def test_temporal_boundary_and_packet_integrity(tmp_path):
    root = fixture(tmp_path)
    graph = GraphStore.load(root)
    case = rows(root / "cases.jsonl")[0]
    units = rows(root / "units.jsonl")
    query, seeds, registry = RetrievalInputAdapter().adapt(
        case["query"], case["hits"], units, graph.manifest
    )
    query["legal_as_of"] = "2024-01-01"
    expansion = expand_from_seeds(graph, registry, query, seeds, case["config"])
    packet = build_packet(graph, registry, query, expansion)
    assert packet["status"] == "READY"
    assert any(
        step["traversal_direction"] == "INCOMING" and step["edge_type"] == "DETAILS_OR_GUIDES"
        for path in packet["paths"]
        for step in path["steps"]
    )
    bad_packet = copy.deepcopy(packet)
    bad_packet["evidence_nodes"][0]["excerpt"] = "invented text"
    with pytest.raises(GraphInputError, match="EXCERPT_MISMATCH"):
        validate_packet(bad_packet, graph, registry)
    query["legal_as_of"] = "2023-12-31"
    earlier = expand_from_seeds(graph, registry, query, seeds, case["config"])
    assert not earlier["candidates"]
    assert any(row["reason_code"] == "OUTSIDE_INTERVAL" for row in earlier["decisions"])


def test_oracle_change_does_not_change_consumer_packet(tmp_path):
    root = fixture(tmp_path)
    first_dir, first = run_fixture(root, tmp_path / "runs")
    expected_path = root / "expected.jsonl"
    expected = rows(expected_path)
    expected[0]["packet_status"] = "INCOMPLETE"
    expected_path.write_text("".join(json.dumps(row) + "\n" for row in expected), encoding="utf-8")
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["output_sha256"]["expected.jsonl"] = hashlib.sha256(
        expected_path.read_bytes()
    ).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    second_dir, second = run_fixture(root, tmp_path / "runs")
    assert first["status"] == "SUCCEEDED" and second["status"] == "FAILED"
    assert json.loads(
        (first_dir / "packets" / "case_000.json").read_text(encoding="utf-8")
    ) == json.loads((second_dir / "packets" / "case_000.json").read_text(encoding="utf-8"))


def test_decision_metric_requires_complete_labels():
    decision = {
        "stage": "RUNTIME_GATE",
        "edge_id": "fixture:e",
        "direction": "INCOMING",
        "from_entity_id": "fixture:a",
        "to_entity_id": "fixture:b",
        "reason_code": "ACCEPTED",
    }
    base = {
        "case_id": "fixture:metric",
        "outcome": "PASS",
        "decisions": [decision],
        "expected_checks": {},
    }
    assert (
        summarize([base])["decision_metrics_by_stage"]["RUNTIME_GATE"]["status"] == "NOT_COMPUTED"
    )
    labelled = {
        **base,
        "expected_checks": {
            "decision_labels_complete": True,
            "decision_labels": {"RUNTIME_GATE": [decision]},
        },
    }
    score = summarize([labelled])["decision_metrics_by_stage"]["RUNTIME_GATE"]
    assert score["precision"]["value"] == 1 and score["recall"]["value"] == 1
