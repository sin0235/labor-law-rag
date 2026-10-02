"""Independent packet ingestion and regression tests for the M1 boundary."""

import copy
import hashlib
import json

import pytest

from labor_law_rag.evaluation.adapters import FixtureInputAdapter, PacketInputAdapter
from labor_law_rag.evaluation.fixture_builder import build
from labor_law_rag.evaluation.runner import run_fixture
from labor_law_rag.retrieval.evidence import build_packet, validate_packet
from labor_law_rag.retrieval.graph import GraphInputError, GraphStore, expand_from_seeds


def setup_case(tmp_path):
    root = tmp_path / "inputs"
    build(root)
    graph = GraphStore.load(root)
    units = [json.loads(line) for line in (root / "units.jsonl").read_text().splitlines()]
    case = json.loads((root / "cases.jsonl").read_text().splitlines()[0])
    query, seeds, registry = FixtureInputAdapter().adapt_case(case, units, graph.manifest)
    packet = build_packet(
        graph, registry, query, expand_from_seeds(graph, registry, query, seeds, case["config"])
    )
    return root, graph, units, case, query, seeds, registry, packet


def test_replay_runs_are_isolated_and_packets_are_unchanged(tmp_path):
    root, *_ = setup_case(tmp_path)
    source, _ = run_fixture(root, tmp_path / "runs")
    original = (source / "packets" / "case_000.json").read_bytes()
    first, a = run_fixture(root, tmp_path / "runs", packet_dir=source / "packets")
    second, b = run_fixture(root, tmp_path / "runs", packet_dir=source / "packets")
    assert len({source, first, second}) == 3
    assert a["status"] == b["status"] == "SUCCEEDED"
    assert a["adapter_name"] == "packet"
    assert len(a["packet_input_hashes"]) == 2
    assert (source / "packets" / "case_000.json").read_bytes() == original
    assert (first / "packets" / "case_000.json").read_bytes() == original
    assert a["summary"]["outcomes"] == {"PASS": 1, "FAIL": 0, "ERROR": 0, "SKIPPED_UNSUPPORTED": 1}


@pytest.mark.parametrize(
    "mutation,reason",
    [
        (lambda p: p.update(schema_version="unknown"), "INVALID_PACKET_SCHEMA"),
        (lambda p: p.update(evidence_nodes={}), "INVALID_PACKET_SCHEMA"),
        (lambda p: p.update(evaluation_mode="NORMATIVE"), "PACKET_GRAPH_ROLE_MISMATCH"),
        (lambda p: p["query_context"].update(legal_as_of="2027-01-01"), "AFTER_SNAPSHOT"),
        (lambda p: p["budget"].update(max_hops=3), "INVALID_PACKET_BUDGET"),
        (lambda p: p["evidence_nodes"][0].update(excerpt="invented"), "EXCERPT_MISMATCH"),
    ],
)
def test_packet_adapter_rejects_tampering(tmp_path, mutation, reason):
    _, graph, units, *_, packet = setup_case(tmp_path)
    mutation(packet)
    path = tmp_path / "packet.json"
    path.write_text(json.dumps(packet), encoding="utf-8")
    with pytest.raises(GraphInputError, match=reason):
        PacketInputAdapter().adapt(path, units, graph)


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"verification_status": "CANDIDATE"}, "UNVERIFIED_EDGE"),
        ({"normative_graph_eligible": False}, "EDGE_NOT_ELIGIBLE"),
        ({"valid_to": "2025-01-01", "end_bound_state": "KNOWN"}, "OUTSIDE_INTERVAL"),
        ({"end_bound_state": "UNKNOWN"}, "UNKNOWN_BOUND"),
        ({"start_bound_state": "NOT_APPLICABLE"}, "UNKNOWN_BOUND"),
        ({"closure_verified_through": "2025-01-01"}, "CLOSURE_NOT_VERIFIED"),
    ],
)
def test_packet_revalidates_path_eligibility(tmp_path, change, reason):
    _, graph, _, _, _, _, registry, packet = setup_case(tmp_path)
    graph.edges["fixture:e_guidance"].update(change)
    with pytest.raises(GraphInputError, match=reason):
        validate_packet(packet, graph, registry)


def test_missing_role_disables_guidance_traversal(tmp_path):
    _, graph, _, case, query, seeds, registry, _ = setup_case(tmp_path)
    query["required_evidence_roles"] = ["DIRECT_RULE"]
    expansion = expand_from_seeds(graph, registry, query, seeds, case["config"])
    assert any(d["reason_code"] == "EDGE_ROLE_NOT_REQUIRED" for d in expansion["decisions"])
    assert not any(
        s["edge_type"] == "DETAILS_OR_GUIDES" for p in expansion["paths"] for s in p["steps"]
    )


def test_packet_errors_are_recorded_and_do_not_stop_other_cases(tmp_path):
    root, *_ = setup_case(tmp_path)
    source, _ = run_fixture(root, tmp_path / "runs")
    packet_path = source / "packets" / "case_000.json"
    packet = json.loads(packet_path.read_text())
    packet["schema_version"] = "bad"
    packet_path.write_text(json.dumps(packet), encoding="utf-8")
    run, result = run_fixture(root, tmp_path / "runs", packet_dir=source / "packets")
    records = [json.loads(line) for line in (run / "records.jsonl").read_text().splitlines()]
    assert result["status"] == "FAILED"
    assert records[0]["error_reason_code"] == "INVALID_PACKET_SCHEMA"
    assert records[1]["outcome"] == "SKIPPED_UNSUPPORTED"


def test_context_edge_is_terminal_not_a_bridge_to_rules(tmp_path):
    _, graph, _, case, query, _, registry, _ = setup_case(tmp_path)
    # A verified legal-basis edge may expose context, never fan out into its rules.
    edge = copy.deepcopy(graph.edges["fixture:e_guidance"])
    edge.update(
        edge_id="fixture:basis",
        edge_type="LEGAL_BASIS",
        basis_kind="ISSUANCE",
        source_entity_id="fixture:v_rule",
        source_version_id="fixture:v_rule",
        target_entity_type="DOCUMENT",
        target_entity_id="fixture:doc",
    )
    graph.edges[edge["edge_id"]] = edge
    graph.outgoing[("PROVISION_VERSION", "fixture:v_rule")] += (edge["edge_id"],)
    _, seeds, _ = FixtureInputAdapter().adapt_case(case, list(registry.values()), graph.manifest)
    result = expand_from_seeds(graph, registry, query, seeds, case["config"])
    context_paths = [
        p for p in result["paths"] if any(s["edge_id"] == "fixture:basis" for s in p["steps"])
    ]
    assert context_paths
    assert all(p["steps"][-1]["edge_id"] == "fixture:basis" for p in context_paths)
    validate_packet(build_packet(graph, registry, query, result), graph, registry)


def add_reference_target(graph, registry):
    node = copy.deepcopy(graph.nodes[("PROVISION_VERSION", "fixture:v_guide")])
    node["entity_id"] = "fixture:v_extra"
    graph.nodes[("PROVISION_VERSION", "fixture:v_extra")] = node
    unit = copy.deepcopy(registry["fixture:u_guide"])
    unit.update(unit_id="fixture:u_extra", source_entity_id="fixture:v_extra")
    registry[unit["unit_id"]] = unit
    edge = copy.deepcopy(graph.edges["fixture:e_guidance"])
    edge.update(
        edge_id="fixture:reference",
        edge_type="REFERENCES",
        target_entity_id="fixture:v_extra",
        reference_text="Synthetic reference",
        reference_kind="PROVISION",
    )
    asserted = copy.deepcopy(graph.edges["fixture:e_source_guide"])
    asserted.update(
        edge_id="fixture:source_extra",
        source_entity_id="fixture:v_extra",
        source_version_id="fixture:v_extra",
    )
    for row in (edge, asserted):
        graph.edges[row["edge_id"]] = row
        source = (row["source_entity_type"], row["source_entity_id"])
        target = (row["target_entity_type"], row["target_entity_id"])
        graph.outgoing[source] = (*graph.outgoing.get(source, ()), row["edge_id"])
        graph.incoming[target] = (*graph.incoming.get(target, ()), row["edge_id"])


def test_second_hop_completes_missing_role(tmp_path):
    _, graph, _, case, query, seeds, registry, _ = setup_case(tmp_path)
    add_reference_target(graph, registry)
    query["required_evidence_roles"].append("DEFINITION")
    query["role_assignments"]["fixture:v_extra"] = ["DEFINITION"]
    one = build_packet(
        graph, registry, query, expand_from_seeds(graph, registry, query, seeds, case["config"])
    )
    assert one["status"] == "INCOMPLETE" and one["missing_roles"] == ["DEFINITION"]
    two = build_packet(
        graph,
        registry,
        query,
        expand_from_seeds(graph, registry, query, seeds, {**case["config"], "max_hops": 2}),
    )
    assert two["status"] == "READY"
    assert any(
        p["semantic_hop_count"] == 2
        and p["steps"][-1]["expansion_reason"] == "MISSING_REQUIRED_ROLE"
        for p in two["paths"]
    )


def test_second_hop_requires_missing_role_or_explicit_chain(tmp_path):
    _, graph, _, case, query, seeds, registry, _ = setup_case(tmp_path)
    add_reference_target(graph, registry)
    config = {**case["config"], "max_hops": 2}
    closed = expand_from_seeds(graph, registry, query, seeds, config)
    assert "fixture:v_extra" not in {row["entity_id"] for row in closed["candidates"]}
    query["required_edge_chains"] = [["DETAILS_OR_GUIDES", "REFERENCES"]]
    opened = expand_from_seeds(graph, registry, query, seeds, config)
    assert "fixture:v_extra" in {row["entity_id"] for row in opened["candidates"]}
    assert any(row.get("expansion_reason") == "REQUIRED_EDGE_CHAIN" for row in opened["decisions"])


def test_required_role_can_replace_low_rank_seed_without_growing_budget(tmp_path):
    _, graph, _, case, query, seeds, registry, _ = setup_case(tmp_path)
    add_reference_target(graph, registry)
    seeds.append(
        {
            **seeds[0],
            "source_entity_id": "fixture:v_extra",
            "unit_ids": ["fixture:u_extra"],
            "rank": 2,
        }
    )
    result = expand_from_seeds(
        graph, registry, query, seeds, {**case["config"], "candidate_budget": 2, "max_nodes": 2}
    )
    assert {row["entity_id"] for row in result["candidates"]} == {
        "fixture:v_rule",
        "fixture:v_guide",
    }
    assert any(row["reason_code"] == "LOW_PRIORITY_SEED_REPLACED" for row in result["decisions"])
    assert build_packet(graph, registry, query, result)["status"] == "READY"


@pytest.mark.parametrize("packet_replay", [False, True])
@pytest.mark.parametrize("expected_error", [False, True])
def test_duplicate_case_cannot_reuse_packet_or_pass_as_expected_error(
    tmp_path, packet_replay, expected_error
):
    root, *_ = setup_case(tmp_path)
    source, _ = run_fixture(root, tmp_path / "runs")
    cases_path = root / "cases.jsonl"
    cases = [json.loads(line) for line in cases_path.read_text().splitlines()]
    cases.append(copy.deepcopy(cases[0]))
    cases_path.write_text("".join(json.dumps(case) + "\n" for case in cases), encoding="utf-8")
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["output_sha256"]["cases.jsonl"] = hashlib.sha256(cases_path.read_bytes()).hexdigest()
    if expected_error:
        expected_path = root / "expected.jsonl"
        expected = [json.loads(line) for line in expected_path.read_text().splitlines()]
        expected[0] = {"case_id": cases[0]["case_id"], "error_reason_code": "INVALID_CASE_ID"}
        expected_path.write_text(
            "".join(json.dumps(row) + "\n" for row in expected), encoding="utf-8"
        )
        manifest["output_sha256"]["expected.jsonl"] = hashlib.sha256(
            expected_path.read_bytes()
        ).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    run, result = run_fixture(
        root, tmp_path / "runs", packet_dir=source / "packets" if packet_replay else None
    )
    records = [json.loads(line) for line in (run / "records.jsonl").read_text().splitlines()]
    assert result["status"] == "FAILED"
    assert records[2]["outcome"] == "ERROR"
    assert records[2]["error_reason_code"] == "INVALID_CASE_ID"
    assert records[2]["output_paths"] == {}
    assert records[1]["outcome"] == "SKIPPED_UNSUPPORTED"
    if not expected_error:
        assert records[0]["outcome"] == "PASS"
        assert result["summary"]["outcomes"]["PASS"] == 1


@pytest.mark.parametrize("authorization", ["chain", "missing_role"])
def test_two_hop_packet_replays_state_and_rejects_removed_authorization(tmp_path, authorization):
    _, graph, _, case, query, seeds, registry, _ = setup_case(tmp_path)
    add_reference_target(graph, registry)
    if authorization == "chain":
        query["required_edge_chains"] = [["DETAILS_OR_GUIDES", "REFERENCES"]]
    else:
        query["required_evidence_roles"].append("DEFINITION")
        query["role_assignments"]["fixture:v_extra"] = ["DEFINITION"]
    packet = build_packet(
        graph,
        registry,
        query,
        expand_from_seeds(graph, registry, query, seeds, {**case["config"], "max_hops": 2}),
    )
    assert packet["status"] == "READY"
    validate_packet(packet, graph, registry)
    if authorization == "chain":
        packet["query_context"].pop("required_edge_chains")
    else:
        packet["query_context"]["required_evidence_roles"].remove("DEFINITION")
        packet["covered_roles"].remove("DEFINITION")
    with pytest.raises(GraphInputError, match="PACKET_TRAVERSAL_MISMATCH"):
        validate_packet(packet, graph, registry)


@pytest.mark.parametrize(
    "mutation,reason",
    [
        (lambda p: p.pop("traversal_seeds"), "INVALID_PACKET_SEEDS"),
        (lambda p: p.update(traversal_seeds=[{}]), "INVALID_PACKET_SEEDS"),
        (lambda p: p["paths"].reverse(), "PACKET_TRAVERSAL_MISMATCH"),
    ],
)
def test_two_hop_replay_requires_seed_context_and_path_order(tmp_path, mutation, reason):
    _, graph, _, case, query, seeds, registry, _ = setup_case(tmp_path)
    add_reference_target(graph, registry)
    query["required_edge_chains"] = [["DETAILS_OR_GUIDES", "REFERENCES"]]
    packet = build_packet(
        graph,
        registry,
        query,
        expand_from_seeds(graph, registry, query, seeds, {**case["config"], "max_hops": 2}),
    )
    mutation(packet)
    with pytest.raises(GraphInputError, match=reason):
        validate_packet(packet, graph, registry)


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"verification_status": "REJECTED"}, "UNVERIFIED_EDGE"),
        ({"verification_status": "CANDIDATE"}, "UNVERIFIED_EDGE"),
        ({"normative_graph_eligible": False}, "EDGE_NOT_ELIGIBLE"),
    ],
)
def test_untrusted_source_assertions_cannot_produce_or_validate_evidence(tmp_path, change, reason):
    _, graph, _, case, query, seeds, registry, original = setup_case(tmp_path)
    for edge in graph.edges.values():
        if edge["edge_type"] == "ASSERTED_BY":
            edge.update(change)
    result = expand_from_seeds(graph, registry, query, seeds, case["config"])
    packet = build_packet(graph, registry, query, result)
    assert packet["status"] == "INCOMPLETE"
    assert packet["evidence_nodes"] == []
    assert any(row["reason_code"] == reason for row in result["decisions"])
    with pytest.raises(GraphInputError, match=reason):
        validate_packet(original, graph, registry)


def test_one_valid_source_assertion_suffices_but_must_match_provenance(tmp_path):
    _, graph, _, case, query, seeds, registry, _ = setup_case(tmp_path)
    original = graph.edges["fixture:e_source_rule"]
    valid = copy.deepcopy(original)
    valid["edge_id"] = "fixture:valid_source_rule"
    graph.edges[valid["edge_id"]] = valid
    key = (original["source_entity_type"], original["source_entity_id"])
    graph.outgoing[key] += (valid["edge_id"],)
    original["verification_status"] = "REJECTED"
    packet = build_packet(
        graph, registry, query, expand_from_seeds(graph, registry, query, seeds, case["config"])
    )
    assert packet["status"] == "READY"
    valid["source_content_hash"] = "wrong"
    with pytest.raises(GraphInputError, match="PROVENANCE_HASH_MISMATCH"):
        validate_packet(packet, graph, registry)


def test_legacy_one_hop_packet_does_not_require_replay_seeds(tmp_path):
    _, graph, _, _, _, _, registry, packet = setup_case(tmp_path)
    packet.pop("traversal_seeds")
    validate_packet(packet, graph, registry)


@pytest.mark.parametrize("graph_role", ["FIXTURE", "NORMATIVE"])
def test_node_artifact_fallback_is_fixture_only_when_assertion_absent(tmp_path, graph_role):
    _, graph, _, case, query, seeds, registry, _ = setup_case(tmp_path)
    graph.manifest["graph_role"] = graph_role
    for key, edge_ids in list(graph.outgoing.items()):
        graph.outgoing[key] = tuple(
            eid for eid in edge_ids if graph.edges[eid]["edge_type"] != "ASSERTED_BY"
        )
    packet = build_packet(
        graph, registry, query, expand_from_seeds(graph, registry, query, seeds, case["config"])
    )
    if graph_role == "NORMATIVE":
        assert packet["status"] == "INCOMPLETE"
        assert packet["evidence_nodes"] == []
    else:
        assert packet["status"] == "READY"
