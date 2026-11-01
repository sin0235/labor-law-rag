"""Kiểm context nội dung và binding citation khi nối engine native."""

import hashlib
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from labor_law_rag.generation.snapshot import SnapshotGenerationError
from labor_law_rag.generation.source_content import generate_content_answer, select_content_context


class Generator:
    def count_evidence_tokens(self, context):
        return sum(len(row["text"]) for row in context["evidence"])

    def generate(self, context):
        return json.dumps(
            {
                "answer": "Quy tắc nguồn",
                "explanation": "",
                "evidence_ids": [context["evidence"][0]["evidence_id"]],
                "abstained": False,
            }
        )


def _native_selection_fixture(units, source_ids, *, question="hỏi", graph=None):
    """Bổ sung contract producer/index cho fixture selector, không cấp eligibility."""
    from labor_law_rag.indexing.metadata import _parse_header

    units = deepcopy(units)
    metadata = {}
    for sid, unit in units.items():
        unit.update(
            source_entity_id=sid,
            source_entity_type="PROVISION_VERSION",
            unit_type="PROVISION_VERSION",
            verification_status="VERIFIED",
            temporal={},
        )
        unit["provenance"].update(
            artifact_sha256="a" * 64,
            source_content_hash="b" * 64,
            source_locator="$.text",
            official_source_url="https://example.test/" + sid,
        )
        sources = unit.get("structural_context_sources", [])
        for part in sources:
            part.update(
                artifact_id=unit["provenance"]["artifact_id"],
                artifact_sha256="a" * 64,
                source_content_sha256="b" * 64,
                verification_basis="SOURCE_BOUND_STRUCTURE",
            )
        document, _, structure = _parse_header(unit["retrieval_text"])
        if document is None:
            document = {"number": "01/TEST", "title": "Nguồn fixture"}
        if not structure["path"]:
            structure = {"path": ["ARTICLE:1", "CLAUSE:" + sid]}
        header = "[DOCUMENT] " + (document["number"] or "") + " — " + (document["title"] or "Nguồn")
        header += "\n[STRUCTURE] " + " > ".join(structure["path"])
        if sources:
            header += "\n[STRUCTURAL_CONTEXT]\n" + "\n".join(part["text"] for part in sources)
        unit["context_header"] = header
        unit["retrieval_text"] = header + "\n[TEXT] " + unit["text_raw"]
        unit["content_hash"] = hashlib.sha256(unit["retrieval_text"].encode()).hexdigest()
        metadata[unit["unit_id"]] = {**unit, "document": document, "structure": structure}
    graph = graph or SimpleNamespace(nodes={}, edges={}, outgoing={})
    engine = SimpleNamespace(
        _load_content_graph=lambda: graph,
        units=list(units.values()),
        units_by_id={u["unit_id"]: u for u in units.values()},
        metadata_by_unit_id=metadata,
    )
    result = {
        "task_mode": "SNAPSHOT_QA",
        "query_plan": {
            "question": question,
            "case_facts": [],
            "issues": [
                {
                    "issue_id": "I1",
                    "text": question,
                    "case_fact_ids": [],
                    "explicit_document_refs": [],
                    "explicit_provision_refs": [],
                    "time_basis": "UNRESOLVED",
                }
            ],
            "explicit_document_refs": [],
            "explicit_provision_refs": [],
        },
        "fused_candidates": [{"source_entity_id": sid} for sid in source_ids],
        "reranked_candidates": [
            {
                "unit_id": units[sid]["unit_id"],
                "source_entity_id": sid,
                "text": units[sid]["retrieval_text"],
                "reranker_score": float(-i),
            }
            for i, sid in enumerate(source_ids)
        ],
        "graph_expansion": {"paths": []},
    }
    return engine, result


def test_native_b0_context_stays_source_bound_and_uses_rendered_budget():
    engine = SimpleNamespace(
        units_by_id={
            "u1": {"provenance": {"artifact_id": "a1"}},
            "u2": {"provenance": {"artifact_id": "a2"}},
        }
    )
    result = {
        "context": {
            "selected_windows": [
                {"evidence_id": "E1", "unit_id": "u1"},
                {"evidence_id": "E2", "unit_id": "u2"},
            ],
            "generator_context": {
                "evidence": [
                    {"evidence_id": "E1", "text": "nguồn"},
                    {"evidence_id": "E2", "text": "nguồn quá dài"},
                ]
            },
        }
    }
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
            return json.dumps(
                {
                    "answer": "Quy tắc",
                    "explanation": "",
                    "evidence_ids": ["outside"],
                    "abstained": False,
                }
            )

    selection = {
        "context": {
            "schema_version": 1,
            "system": "C1",
            "task_mode": "SNAPSHOT_QA",
            "question": "hỏi",
            "evidence": [{"evidence_id": "E1", "text": "nguồn"}],
        },
        "citation_sources": {"E1": {"unit_id": "u1"}},
    }
    with pytest.raises(SnapshotGenerationError, match="ngoài corpus"):
        generate_content_answer(selection, ForeignCitation())


@pytest.mark.parametrize("system", ["B0", "C1"])
def test_generated_explanation_cannot_add_conditions_to_source_quotes(system):
    class AddsCondition(Generator):
        def generate(self, context):
            return json.dumps(
                {
                    "answer": "Hợp đồng bắt buộc bằng văn bản.",
                    "explanation": "Bắt buộc bằng văn bản.",
                    "evidence_ids": ["E1"],
                    "abstained": False,
                }
            )

    text = "Hợp đồng lao động là sự thỏa thuận giữa hai bên."
    selection = {
        "context": {
            "schema_version": 1,
            "system": system,
            "task_mode": "SNAPSHOT_QA",
            "question": "Hợp đồng là gì?",
            "evidence": [{"evidence_id": "E1", "text": text}],
        },
        "citation_sources": {"E1": {"unit_id": "u1", "source_text": text}},
    }
    result = generate_content_answer(selection, AddsCondition())
    assert result["answer"]["answer"] == text
    assert result["answer"]["explanation"] == ""
    assert result["output_format"] == "SOURCE_SELECTION_THEN_CORPUS_QUOTATIONS_V1"
    assert "bằng văn bản" in json.loads(result["raw_output"])["answer"]


def test_source_quote_cannot_substitute_text_outside_the_context():
    selection = {
        "context": {
            "schema_version": 1,
            "system": "C1",
            "task_mode": "SNAPSHOT_QA",
            "question": "hỏi",
            "evidence": [{"evidence_id": "E1", "text": "nguồn"}],
        },
        "citation_sources": {"E1": {"unit_id": "u1", "source_text": "nguồn đã sửa"}},
    }
    with pytest.raises(ValueError, match="khác nguyên văn"):
        generate_content_answer(selection, Generator())


@pytest.mark.parametrize("fits", [True, False])
def test_c1_keeps_bound_chapeau_and_target_atomic_within_budget(fits):
    units = {
        "child": {
            "unit_id": "uc",
            "text_raw": "con",
            "retrieval_text": "con",
            "provenance": {"artifact_id": "a"},
            "structural_context_sources": [{"kind": "DIRECT_CONTENT", "text": "lời dẫn"}],
        }
    }
    engine, result = _native_selection_fixture(units, ["child"])
    size = len(engine.units_by_id["uc"]["retrieval_text"])
    selection = select_content_context(
        engine, "C1", "hỏi", result, Generator(), token_budget=size if fits else size - 1
    )
    assert len(selection["context"]["evidence"]) == int(fits)
    assert selection["token_count"] <= selection["token_budget"]
    if fits:
        assert "lời dẫn" in selection["context"]["evidence"][0]["text"]
        assert generate_content_answer(selection, Generator())["quotes"][0]["text"] == "con"


@pytest.mark.parametrize("failure", [None, "unproved", "other_artifact", "ambiguous"])
def test_context_chain_uses_only_verified_unique_ancestors_from_same_artifact(monkeypatch, failure):
    from labor_law_rag.retrieval import c1_content

    units = {
        key: {
            "unit_id": key,
            "source_entity_id": key,
            "retrieval_text": text,
            "text_raw": text,
            "provenance": {"artifact_id": "a"},
        }
        for key, text in [("child", "6 tháng"), ("parent", "Điều kiện hưởng trợ cấp")]
    }
    graph = SimpleNamespace(
        nodes={
            ("PROVISION_VERSION", "child"): {"provision_id": "ic"},
            ("PROVISION_VERSION", "parent"): {"provision_id": "ip"},
        },
        edges={
            "p": {"edge_type": "STRUCTURAL_PARENT", "target_entity_id": "ip"},
            "v": {"edge_type": "HAS_VERSION", "target_entity_id": "parent"},
        },
        outgoing={("PROVISION_IDENTITY", "ic"): ["p"], ("PROVISION_IDENTITY", "ip"): ["v"]},
    )
    monkeypatch.setattr(
        c1_content, "_content_structural_proof_ok", lambda *args: failure != "unproved"
    )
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


def test_reranker_keeps_the_indexed_owner_instead_of_the_article_context(monkeypatch):
    from labor_law_rag.retrieval import c1_content

    parent = {
        "unit_id": "up",
        "source_entity_id": "parent",
        "text_raw": "Điều kiện: đủ 6 tháng.",
        "retrieval_text": "[TEXT] Điều kiện: đủ 6 tháng.",
        "provenance": {"artifact_id": "a"},
    }
    child = {
        "unit_id": "uc",
        "source_entity_id": "child",
        "text_raw": "đủ 6 tháng.",
        "retrieval_text": "[TEXT] đủ 6 tháng.",
        "provenance": {"artifact_id": "a"},
    }
    monkeypatch.setattr(c1_content, "content_unit_chain", lambda *args: [parent, child])
    graph = SimpleNamespace(nodes={})
    windows, contexts, sources = c1_content.content_reranker_windows(
        graph, {"child": child}, ["child"]
    )
    assert windows == [
        {"unit_id": "uc", "source_entity_id": "child", "text": child["retrieval_text"]}
    ]
    assert windows[0]["text"].count("đủ 6 tháng.") == 1
    assert contexts == {"uc": ["uc"]}
    assert sources["uc"][0]["source_entity_id"] == "child"
    engine, result = _native_selection_fixture({"child": child, "parent": parent}, ["child"])
    monkeypatch.undo()
    selected = select_content_context(engine, "C1", "hỏi", result, Generator(), token_budget=100)
    assert [r["unit_id"] for r in selected["citation_sources"].values()] == ["uc"]
    assert next(iter(selected["citation_sources"].values()))["source_text"] == child["text_raw"]


def test_context_selector_rejects_graph_paths_without_proof():
    units = {
        key: {
            "unit_id": key,
            "retrieval_text": "x" * 20,
            "text_raw": "x" * 20,
            "provenance": {"artifact_id": key},
        }
        for key in ("source", "target-1", "target-2", "target-3")
    }
    engine, result = _native_selection_fixture(units, list(units))
    result["graph_expansion"]["paths"] = [
        {"source_entity_id": "source", "target_entity_id": key}
        for key in ("target-1", "target-2", "target-3")
    ]
    with pytest.raises(ValueError, match="edge IDs"):
        select_content_context(engine, "C1", "hỏi", result, Generator(), token_budget=50)
