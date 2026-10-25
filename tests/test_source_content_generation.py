"""Kiểm context nội dung và binding citation khi nối engine native."""

import json
from types import SimpleNamespace

import pytest

from labor_law_rag.generation.snapshot import SnapshotGenerationError
from labor_law_rag.generation.source_content import generate_content_answer, select_content_context


class Generator:
    def count_evidence_tokens(self, context):
        return sum(len(row["text"]) for row in context["evidence"])

    def generate(self, context):
        return json.dumps({"answer": "Quy tắc nguồn", "explanation": "",
                           "evidence_ids": [context["evidence"][0]["evidence_id"]],
                           "abstained": False})


def test_native_b0_context_stays_source_bound_and_uses_rendered_budget():
    engine = SimpleNamespace(units_by_id={"u1": {"provenance": {"artifact_id": "a1"}},
                                         "u2": {"provenance": {"artifact_id": "a2"}}})
    result = {"context": {
        "selected_windows": [{"evidence_id": "E1", "unit_id": "u1"},
                             {"evidence_id": "E2", "unit_id": "u2"}],
        "generator_context": {"evidence": [{"evidence_id": "E1", "text": "nguồn"},
                                            {"evidence_id": "E2", "text": "nguồn quá dài"}]},
    }}
    selection = select_content_context(engine, "B0", "câu hỏi", result, Generator(), token_budget=5)
    assert selection["token_count"] == 5
    assert len(selection["context"]["evidence"]) == 1
    answer = generate_content_answer(selection, Generator())
    assert answer["citations"][0]["provenance"]["artifact_id"] == "a1"
    assert answer["normative_answer_verified"] is False
    assert selection["omissions"][0]["reason"] == "GROUP_OVER_BUDGET"


def test_content_generation_cannot_cite_evidence_outside_context():
    class ForeignCitation(Generator):
        def generate(self, context):
            return json.dumps({"answer": "Quy tắc", "explanation": "",
                               "evidence_ids": ["outside"], "abstained": False})

    selection = {"context": {"schema_version": 1, "system": "C1", "task_mode": "SNAPSHOT_QA",
                             "question": "hỏi", "evidence": [{"evidence_id": "E1", "text": "nguồn"}]},
                 "citation_sources": {"E1": {"unit_id": "u1"}}}
    with pytest.raises(SnapshotGenerationError, match="ngoài corpus"):
        generate_content_answer(selection, ForeignCitation())


@pytest.mark.parametrize("system", ["B0", "C1"])
def test_generated_explanation_cannot_add_conditions_to_source_quotes(system):
    class AddsCondition(Generator):
        def generate(self, context):
            return json.dumps({"answer": "Hợp đồng bắt buộc bằng văn bản.",
                               "explanation": "Bắt buộc bằng văn bản.",
                               "evidence_ids": ["E1"], "abstained": False})

    text = "Hợp đồng lao động là sự thỏa thuận giữa hai bên."
    selection = {"context": {"schema_version": 1, "system": system, "task_mode": "SNAPSHOT_QA",
                             "question": "Hợp đồng là gì?",
                             "evidence": [{"evidence_id": "E1", "text": text}]},
                 "citation_sources": {"E1": {"unit_id": "u1", "source_text": text}}}
    result = generate_content_answer(selection, AddsCondition())
    assert result["answer"]["answer"] == text
    assert result["answer"]["explanation"] == ""
    assert result["output_format"] == "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1"
    assert "bằng văn bản" in json.loads(result["raw_output"])["answer"]


def test_source_quote_cannot_substitute_text_outside_the_context():
    selection = {"context": {"schema_version": 1, "system": "C1", "task_mode": "SNAPSHOT_QA",
                             "question": "hỏi", "evidence": [{"evidence_id": "E1", "text": "nguồn"}]},
                 "citation_sources": {"E1": {"unit_id": "u1", "source_text": "nguồn đã sửa"}}}
    with pytest.raises(ValueError, match="khác nguyên văn"):
        generate_content_answer(selection, Generator())


@pytest.mark.parametrize("budget,expected_count", [(7, 2), (6, 0)])
def test_c1_keeps_ancestor_group_atomic_within_same_source(monkeypatch, budget, expected_count):
    from labor_law_rag.retrieval import c1_content

    units = {"child": {"unit_id": "uc", "source_entity_id": "child",
                       "retrieval_text": "con", "text_raw": "con",
                       "provenance": {"artifact_id": "a"}},
             "parent": {"unit_id": "up", "source_entity_id": "parent",
                        "retrieval_text": "dẫn ", "text_raw": "dẫn ",
                        "provenance": {"artifact_id": "a"}}}
    graph = SimpleNamespace(nodes={
        ("PROVISION_VERSION", "child"): {"provision_id": "ic"},
        ("PROVISION_VERSION", "parent"): {"provision_id": "ip"},
        ("PROVISION_IDENTITY", "ic"): {"parent_id": "ip"},
        ("PROVISION_IDENTITY", "ip"): {},
    }, edges={"parent": {"edge_type": "STRUCTURAL_PARENT", "target_entity_id": "ip"},
              "version": {"edge_type": "HAS_VERSION", "target_entity_id": "parent"}},
        outgoing={("PROVISION_IDENTITY", "ic"): ["parent"],
                  ("PROVISION_IDENTITY", "ip"): ["version"]})
    engine = SimpleNamespace(_load_content_graph=lambda: graph,
                             units_by_id={row["unit_id"]: row for row in units.values()})
    monkeypatch.setattr(c1_content, "_content_units", lambda _: units)
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok", lambda *args: True)
    result = {"task_mode": "SNAPSHOT_QA", "graph_expansion": {"paths": []},
              "reranked_candidates": [{"source_entity_id": "child"}]}
    selection = select_content_context(engine, "C1", "hỏi", result, Generator(), token_budget=budget)
    assert len(selection["context"]["evidence"]) == expected_count
    assert selection["token_count"] <= budget


@pytest.mark.parametrize("failure", [None, "unproved", "other_artifact", "ambiguous"])
def test_context_chain_uses_only_verified_unique_ancestors_from_same_artifact(monkeypatch, failure):
    from labor_law_rag.retrieval import c1_content

    units = {key: {"unit_id": key, "source_entity_id": key, "retrieval_text": text, "text_raw": text,
                   "provenance": {"artifact_id": "a"}}
             for key, text in [("child", "6 tháng"), ("parent", "Điều kiện hưởng trợ cấp")]}
    graph = SimpleNamespace(nodes={
        ("PROVISION_VERSION", "child"): {"provision_id": "ic"},
        ("PROVISION_VERSION", "parent"): {"provision_id": "ip"},
    }, edges={"p": {"edge_type": "STRUCTURAL_PARENT", "target_entity_id": "ip"},
              "v": {"edge_type": "HAS_VERSION", "target_entity_id": "parent"}},
        outgoing={("PROVISION_IDENTITY", "ic"): ["p"],
                  ("PROVISION_IDENTITY", "ip"): ["v"]})
    monkeypatch.setattr(c1_content, "_content_structural_proof_ok",
                        lambda *args: failure != "unproved")
    if failure == "other_artifact":
        units["parent"]["provenance"]["artifact_id"] = "b"
    elif failure == "ambiguous":
        units["second"] = {**units["parent"], "unit_id": "second", "source_entity_id": "second"}
        graph.nodes["PROVISION_VERSION", "second"] = {"provision_id": "ip"}
    versions = {"ip": [key for key in units if key != "child"]}
    chain = c1_content.content_unit_chain(graph, units, "child", versions)
    assert [row["unit_id"] for row in chain] == (
        ["parent", "child"] if failure is None else ["child"]
    )


def test_reranker_keeps_target_while_generation_deduplicates_ancestor(monkeypatch):
    from labor_law_rag.retrieval import c1_content

    parent = {"unit_id": "up", "source_entity_id": "parent", "text_raw": "Điều kiện: đủ 6 tháng.",
              "retrieval_text": "[TEXT] Điều kiện: đủ 6 tháng.", "provenance": {"artifact_id": "a"}}
    child = {"unit_id": "uc", "source_entity_id": "child", "text_raw": "đủ 6 tháng.",
             "retrieval_text": "[TEXT] đủ 6 tháng.", "provenance": {"artifact_id": "a"}}
    monkeypatch.setattr(c1_content, "content_unit_chain", lambda *args: [parent, child])
    graph = SimpleNamespace(nodes={})
    windows, contexts, sources = c1_content.content_reranker_windows(
        graph, {"child": child}, ["child"]
    )
    assert windows == [{"unit_id": "uc", "source_entity_id": "child", "text": child["retrieval_text"]}]
    assert contexts == {"uc": ["uc"]}
    assert sources == {"uc": []}
    engine = SimpleNamespace(_load_content_graph=lambda: graph, units_by_id={"uc": child, "up": parent})
    monkeypatch.setattr(c1_content, "_content_units", lambda _: {"child": child})
    result = {"task_mode": "SNAPSHOT_QA", "reranked_candidates": [{"source_entity_id": "child"}]}
    selected = select_content_context(engine, "C1", "hỏi", result, Generator(), token_budget=100)
    assert [r["evidence_id"] for r in selected["context"]["evidence"]] == ["up"]
    assert selected["citation_sources"]["up"]["source_text"] == parent["text_raw"]


def test_graph_candidate_targets_do_not_evict_top_ranked_source(monkeypatch):
    from labor_law_rag.retrieval import c1_content

    units = {key: {"unit_id": key, "retrieval_text": "x" * 20, "text_raw": "x" * 20,
                   "provenance": {"artifact_id": key}}
             for key in ("source", "target-1", "target-2", "target-3")}
    engine = SimpleNamespace(_load_content_graph=lambda: SimpleNamespace(nodes={}),
                             units_by_id=units)
    monkeypatch.setattr(c1_content, "_content_units", lambda _: units)
    result = {"task_mode": "SNAPSHOT_QA",
              "reranked_candidates": [{"source_entity_id": key} for key in units],
              "graph_expansion": {"paths": [
                  {"source_entity_id": "source", "target_entity_id": key}
                  for key in ("target-1", "target-2", "target-3")]}}
    selection = select_content_context(engine, "C1", "hỏi", result, Generator(), token_budget=50)
    assert [row["evidence_id"] for row in selection["context"]["evidence"]] == ["source", "target-1"]
    assert set(selection["citation_sources"]) == {"source", "target-1"}
    assert selection["token_count"] <= 50
