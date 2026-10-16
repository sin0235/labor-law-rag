"""F3: real upstream graph paths must survive selection/context/QA handoff."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from types import MappingProxyType
from typing import ClassVar

import pytest

from labor_law_rag.generation.context import prompt_messages, validate_generator_context
from labor_law_rag.generation.qa import QAPipeline
from labor_law_rag.generation.replay import load_record, replay
from labor_law_rag.generation.verifier import VerificationError, validate_bound_context
from labor_law_rag.retrieval.c1_evidence import select_c1_evidence
from labor_law_rag.retrieval.evidence import build_packet, validate_packet
from labor_law_rag.retrieval.graph import GraphInputError, expand_from_seeds
from labor_law_rag.temporal.eligibility import query_plan_sha256
from tests.support_v2 import atomic_output, bind_v2
from tests.unit.test_c1_evidence import _counter, _metadata, _renderer
from tests.unit.test_content_graph_runtime import _content_unit, _history_fixture
from tests.unit.test_evidence_qa_regressions import ControlledNLI


def _two_edge_graph(unit_suffix=""):
    graph, eligibility, query, first_edge = _history_fixture()
    last = copy.deepcopy(graph.nodes[("PROVISION_VERSION", "version-b")])
    last["entity_id"] = "version-c"
    last["text_raw"] = "Điều kiện được hưởng gồm các trường hợp sau."
    last["content_hash"] = hashlib.sha256(last["text_raw"].encode()).hexdigest()
    last["source_content_verification"]["version_content_sha256"] = last["content_hash"]
    graph.nodes[("PROVISION_VERSION", "version-c")] = last
    middle = graph.nodes[("PROVISION_VERSION", "version-b")]
    proof = middle["source_content_verification"]
    second_edge = {
        **copy.deepcopy(first_edge),
        "edge_id": "edge:reference-b-c",
        "source_entity_id": "version-b",
        "target_entity_id": "version-c",
        "source_version_id": "version-b",
        "artifact_id": proof["artifact_id"],
        "artifact_locator": proof["source_locator"],
        "source_content_hash": proof["source_content_sha256"],
        "source_content_verification": copy.deepcopy(proof),
        "source_span_end": len(middle["text_raw"]),
        "source_span_text": middle["text_raw"],
        "reference_text": middle["text_raw"],
    }
    graph.edges[second_edge["edge_id"]] = second_edge
    graph.outgoing[("PROVISION_VERSION", "version-b")] = (second_edge["edge_id"],)
    graph.incoming[("PROVISION_VERSION", "version-c")] = (second_edge["edge_id"],)
    query.update(
        question="Synthetic rule and exception in 2022?",
        case_facts=[],
        legal_interval={"start": "2022-01-01", "end": "2022-12-31"},
        required_evidence_roles=["DIRECT_RULE", "CONDITION_EXCEPTION"],
    )
    query["issues"][0].update(
        text=query["question"],
        legal_as_of=None,
        legal_interval=query["legal_interval"],
        time_basis="LEGAL_INTERVAL:2022-01-01..2022-12-31 (request)",
        case_fact_ids=[],
        required_evidence_roles=query["required_evidence_roles"],
    )
    entity_ids = {"version-a", "version-b", "version-c"}
    source_proofs = dict(eligibility.source_proof_by_entity)
    source_proofs["version-c"] = {
        **source_proofs["version-b"],
        "version_content_sha256": last["content_hash"],
    }
    segment = {"start_inclusive": "2022-01-01", "end_exclusive": "2023-01-01"}
    eligibility = replace(
        eligibility,
        query_plan_sha256=query_plan_sha256(query),
        eligible_entity_ids_by_issue=MappingProxyType({"history-1": frozenset(entity_ids)}),
        decision_status_by_issue_entity=MappingProxyType(
            {("history-1", entity_id): "TRUE" for entity_id in entity_ids}
        ),
        applicable_segments_by_issue_entity=MappingProxyType(
            {("history-1", entity_id): (segment,) for entity_id in entity_ids}
        ),
        source_proof_by_entity=MappingProxyType(source_proofs),
    )
    units = {f"unit:{entity_id}": _content_unit(graph, entity_id) for entity_id in entity_ids}
    for unit in units.values():
        unit["unit_id"] += unit_suffix
        unit["provenance"]["official_source_url"] = "https://example.org/synthetic-source"
    units = {unit["unit_id"]: unit for unit in units.values()}
    seeds = [
        {
            "rank": 1,
            "source_entity_type": "PROVISION_VERSION",
            "source_entity_id": "version-a",
            "unit_ids": ["unit:version-a" + unit_suffix],
        }
    ]
    expansion = expand_from_seeds(
        graph,
        units,
        query,
        seeds,
        {
            "max_hops": 2,
            "max_nodes": 100,
            "candidate_budget": 100,
            "max_paths": 20,
            "max_physical_steps": 4,
        },
        eligibility_context=eligibility,
        issue_id="history-1",
    )
    packet = build_packet(
        graph, units, query, expansion, eligibility_context=eligibility, issue_id="history-1"
    )
    packet["issue_id"] = "history-1"
    return graph, eligibility, query, units, packet


@pytest.mark.parametrize("unit_suffix", ["", ":reordered"])
def test_repeated_relation_type_path_survives_graph_selector_context_and_qa(unit_suffix, tmp_path):
    graph, eligibility, plan, units, issue_packet = _two_edge_graph(unit_suffix)
    validate_packet(issue_packet, graph, units, eligibility_context=eligibility)
    assert issue_packet["status"] == "READY"
    upstream = next(path for path in issue_packet["paths"] if len(path["steps"]) == 2)
    assert [step["edge_type"] for step in upstream["steps"]] == ["REFERENCES", "REFERENCES"]
    assert [step["traversal_direction"] for step in upstream["steps"]] == ["OUTGOING"] * 2
    assert len({step["edge_id"] for step in upstream["steps"]}) == 2
    if unit_suffix:
        by_version = {
            n["source_entity_id"]: n["evidence_id"] for n in issue_packet["evidence_nodes"]
        }
        traversal_ids = [by_version[ref["entity_id"]] for ref in upstream["node_refs"]]
        assert traversal_ids != sorted(traversal_ids)
    ranked = [
        {"unit_id": unit_id, "source_entity_id": unit["source_entity_id"], "reranker_score": 1.0}
        for unit_id, unit in sorted(units.items())
    ]
    selected = select_c1_evidence(
        plan,
        [issue_packet],
        ranked,
        {unit_id: _metadata(unit_id, str(index)) for index, unit_id in enumerate(sorted(units))},
        units,
        token_budget=100,
        render_evidence_body=_renderer,
        count_evidence_body_tokens=_counter,
    )
    assert selected["status"] == "READY"
    context = validate_generator_context(selected["generator_context"])
    path = next(path for path in context["evidence_path"] if len(path["edge_ids"]) == 2)
    assert path["relation_types"] == ["REFERENCES", "REFERENCES"]
    assert path["edge_ids"] == [step["edge_id"] for step in upstream["steps"]]
    prompt_text = prompt_messages(context)[1]["content"]
    prompt = json.loads(prompt_text[prompt_text.index("{") :])
    assert path in prompt["evidence_path"]
    receipt = {
        "query_plan_sha256": query_plan_sha256(plan),
        "logical_units_sha256": "c" * 64,
        "decisions": [
            {"issue_id": "history-1", "source_entity_id": entity_id, "status": "TRUE"}
            for entity_id in ("version-a", "version-b", "version-c")
        ],
    }
    packet = {
        "schema_version": 1,
        "system": "C1",
        "status": "READY",
        "query_plan": plan,
        "generator_context": context,
        "selected_evidence": selected["selected_evidence"],
        "selected_paths": selected["selected_paths"],
        "issue_packets": [issue_packet],
        "eligibility_receipt": receipt,
    }

    context = bind_v2(context, packet)
    validate_bound_context(context, packet)
    changed = copy.deepcopy(packet)
    changed["selected_paths"] = copy.deepcopy(changed["selected_paths"])
    projected = changed["generator_context"]["evidence_path"][0]
    projected["edge_ids"][0] = "edge:tampered"
    # Coediting the selection cannot replace the path replayed upstream.
    changed["selected_paths"][0]["path"]["steps"][0]["edge_id"] = "edge:tampered"
    with pytest.raises(VerificationError):
        validate_bound_context(changed["generator_context"], changed)

    class Retriever:
        def retrieve(self, question, **options):
            return {
                "system": "C1",
                "status": "RETRIEVAL_COMPLETE",
                "query_plan": plan,
                "generator_context": context,
                "evidence_packet": packet,
            }

    class Generator:
        model_info: ClassVar[dict] = {"name": "step1-handoff-double"}

        def count_evidence_tokens(self, actual):
            return _counter(actual["evidence"])

        def generate(self, actual):
            assert actual == context
            assert "eligibility_receipt" not in actual
            return json.dumps(atomic_output(actual))

    result = QAPipeline(
        Retriever(),
        system="C1",
        generator=Generator(),
        semantic_verifier=ControlledNLI("entailment"),
    ).run(plan["question"], artifact_dir=tmp_path / "qa-receipt")
    assert result["response"]["status"] == "ANSWERED"
    assert path in result["response"]["evidence_path"]
    assert {row["version_id"] for row in result["response"]["citations"]} == {
        "version-a",
        "version-b",
        "version-c",
    }
    assert replay(tmp_path / "qa-receipt")["response"] == result["response"]
    _, recorded = load_record(tmp_path / "qa-receipt")
    assert recorded["packet"]["issue_packets"] == [issue_packet]
    assert recorded["packet"]["selected_paths"] == packet["selected_paths"]
    assert any(
        row["classification"] == "PROVENANCE" for row in result["trace"]["citation_classifications"]
    )


@pytest.mark.parametrize("mutation", ["edge-id", "direction", "endpoint", "cycle", "interval"])
def test_repeated_relation_type_does_not_relax_upstream_path_validation(mutation):
    graph, eligibility, _, units, packet = _two_edge_graph()
    changed = copy.deepcopy(packet)
    path = next(path for path in changed["paths"] if len(path["steps"]) == 2)
    if mutation == "edge-id":
        path["steps"][1]["edge_id"] = "edge:nonexistent"
    elif mutation == "direction":
        path["steps"][1]["traversal_direction"] = "INCOMING"
    elif mutation == "endpoint":
        path["steps"][1]["target_entity_id"] = "version-a"
    elif mutation == "cycle":
        path["node_refs"][-1] = copy.deepcopy(path["node_refs"][0])
    else:
        path["applicable_interval"]["end_exclusive"] = "2023-01-02"
    with pytest.raises(GraphInputError):
        validate_packet(changed, graph, units, eligibility_context=eligibility)
