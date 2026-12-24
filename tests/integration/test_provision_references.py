"""Dẫn chiếu phải giữ đúng độ hạt, span nguồn và biên snapshot/normative."""

import hashlib
from copy import deepcopy
from typing import Any

import pytest

from labor_law_rag.cross_document.provision_references import (
    provision_reference_spans,
    resolve_provision_references,
)
from labor_law_rag.graph.materialize import _content_provision_reference_edges, validate_graph
from labor_law_rag.retrieval.graph import (
    GraphInputError,
    _content_semantic_source_proof_ok,
    validate_endpoint_links,
)


def _fixture(text="Theo khoản 4 Điều 97 của Bộ luật này."):
    digest = hashlib.sha256(text.encode()).hexdigest()
    proof = {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": "artifact:1",
        "artifact_sha256": "a" * 64,
        "source_content_sha256": "b" * 64,
        "version_content_sha256": digest,
        "source_locator": "$.html_elements[1]",
        "source_element_indexes": [1],
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }
    unit = {
        "source_entity_id": "version:1",
        "text_raw": text,
        "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
        "source_content_verification": proof,
        "provenance": {
            "artifact_id": "artifact:1",
            "artifact_sha256": "a" * 64,
            "source_content_hash": "b" * 64,
            "source_locator": "$.html_elements[1]",
        },
        "temporal": {"start_bound_state": "UNKNOWN", "end_bound_state": "CONFLICT"},
    }
    versions = {"version:1": {"provision_id": "provision:1"}}
    identities = {
        pid: {"provision_id": pid, "document_id": "document:1", "path": path}
        for pid, path in (
            ("provision:1", ["ARTICLE:35", "CLAUSE:2", "POINT:b"]),
            ("provision:97", ["ARTICLE:97"]),
            ("provision:97.4", ["ARTICLE:97", "CLAUSE:4"]),
        )
    }
    documents = {
        "document:1": {
            "document_id": "document:1",
            "number_normalized": "45/2019/QH14",
            "type_raw": "Luật",
            "title": "Bộ luật Lao động",
            "artifact_id": "artifact:1",
        }
    }
    nodes: dict[tuple[str, str], dict[str, Any]] = {
        ("SOURCE_ARTIFACT", "artifact:1"): {
            "entity_type": "SOURCE_ARTIFACT",
            "entity_id": "artifact:1",
            "sha256": "a" * 64,
        }
    }
    for pid, row in identities.items():
        binding = {
            "node_candidate_id": f"candidate:{pid}",
            "document_id": "document:1",
            "artifact_id": "artifact:1",
            "artifact_sha256": "a" * 64,
            "source_content_sha256": "b" * 64,
            "source_locator": "$.html_elements[1]",
            "source_element_indexes": [1],
            "structure_verification_status": "CANDIDATE",
        }
        nodes[("PROVISION_IDENTITY", pid)] = {
            **row,
            "entity_type": "PROVISION_IDENTITY",
            "entity_id": pid,
            "source_node_candidate_id": binding["node_candidate_id"],
            "source_structure_binding": binding,
        }
    nodes[("DOCUMENT", "document:1")] = {
        **documents["document:1"],
        "entity_type": "DOCUMENT",
        "entity_id": "document:1",
        "official_number": "45/2019/QH14",
        "document_type": "Luật",
        "canonical_artifact_id": "artifact:1",
    }
    nodes[("PROVISION_VERSION", "version:1")] = {
        "entity_type": "PROVISION_VERSION",
        "entity_id": "version:1",
        "provision_id": "provision:1",
        "text_raw": text,
        "content_hash": digest,
        "source_content_verification": proof,
        "artifact_id": "artifact:1",
        "artifact_locator": "$.html_elements[1]",
        "source_content_hash": "b" * 64,
    }
    for node in nodes.values():
        node["snapshot_id"] = "snapshot:test"
    return {"version:1": unit}, versions, identities, documents, nodes


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        ("Khoản 4 Điều 97 của Bộ luật này", [["ARTICLE:97", "CLAUSE:4"]]),
        (
            "Điểm b, khoản 2, Điều 35 của Luật số 45/2019/QH14",
            [["ARTICLE:35", "CLAUSE:2", "POINT:b"]],
        ),
        ("Điều 35, Điều 97 của Luật số 45/2019/QH14", [["ARTICLE:35"], ["ARTICLE:97"]]),
        (
            "Khoản 2 và khoản 4 Điều 97 của Luật số 45/2019/QH14",
            [["ARTICLE:97", "CLAUSE:2"], ["ARTICLE:97", "CLAUSE:4"]],
        ),
    ],
)
def test_existing_grammar_keeps_scope_and_exact_offsets(text, keys):
    raw = f"Tiền tố. {text}. Hậu tố."
    references = provision_reference_spans(raw)
    assert len(references) == 1
    reference = references[0]
    assert reference["reference_scope_complete"]
    assert [row["structure_key"] for row in reference["parsed_references"]] == keys
    assert raw[reference["source_span_start"] : reference["source_span_end"]] == text


@pytest.mark.parametrize(
    "text",
    [
        "Theo khoản 4 Điều 97 của Bộ luật này.",
        "Theo khoản 4 Điều 97 của Luật số 45/2019/QH14.",
    ],
)
def test_bind_exact_clause_without_claiming_effectivity(text):
    units, versions, identities, documents, nodes = _fixture(text)
    before = deepcopy(units)
    facts, ledger = resolve_provision_references(units, versions, identities, documents)
    assert not ledger and len(facts) == 1
    assert facts[0]["target_provision_id"] == "provision:97.4"
    edges, ledger = _content_provision_reference_edges(units, versions, nodes, "snapshot:test")
    assert not ledger and len(edges) == 1
    edge = edges[0]
    assert edge["target_entity_type"] == "PROVISION_IDENTITY"
    assert edge["target_entity_id"] == "provision:97.4"
    assert edge["normative_graph_eligible"] is False
    assert edge["start_bound_state"] == edge["end_bound_state"] == "NOT_APPLICABLE"
    assert _content_semantic_source_proof_ok(edge, nodes)
    validate_graph(list(nodes.values()), edges, "snapshot:test", graph_role="CONTENT_QUERY_SCOPED")
    validate_endpoint_links(list(nodes.values()), edges, graph_role="CONTENT_QUERY_SCOPED")
    with pytest.raises(GraphInputError, match="REFERENCE_SOURCE_OR_TARGET_BINDING_MISMATCH"):
        validate_endpoint_links(list(nodes.values()), edges, graph_role="NORMATIVE")
    assert units == before


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("duplicate_document", "REFERENCE_DOCUMENT_NOT_UNIQUE"),
        ("duplicate_identity", "REFERENCE_PROVISION_NOT_UNIQUE"),
        ("missing_target", "REFERENCE_PROVISION_NOT_UNIQUE"),
        ("wrong_kind", "REFERENCE_DOCUMENT_SCOPE_UNRESOLVED"),
        ("corrupt_source", "REFERENCE_SOURCE_OR_SCOPE_UNRESOLVED"),
    ],
)
def test_ambiguity_missing_target_and_source_corruption_stay_in_ledger(change, reason):
    units, versions, identities, documents, _nodes = _fixture(
        "Theo khoản 4 Điều 97 của Luật số 45/2019/QH14.",
    )
    if change == "duplicate_document":
        documents["document:2"] = {**documents["document:1"], "document_id": "document:2"}
    elif change == "duplicate_identity":
        identities["duplicate"] = {**identities["provision:97.4"], "provision_id": "duplicate"}
    elif change == "missing_target":
        identities.pop("provision:97.4")
    elif change == "wrong_kind":
        documents["document:1"]["type_raw"] = "Nghị định"
    else:
        units["version:1"]["source_content_verification"]["version_content_sha256"] = "c" * 64
    facts, ledger = resolve_provision_references(units, versions, identities, documents)
    assert not facts and ledger[0]["reason"] == reason


@pytest.mark.parametrize(
    "change",
    [
        "quoted",
        "amending_title",
        "different_artifact",
        "range",
        "clause_range",
        "unquoted_amendment",
    ],
)
def test_self_reference_never_guesses_quoted_or_amending_scope(change):
    text = (
        "Sửa thành “Theo khoản 4 Điều 97 của Bộ luật này.”"
        if change == "quoted"
        else (
            "Theo Điều 35 đến Điều 97 của Bộ luật này."
            if change == "range"
            else "Theo các khoản 1 đến 4 Điều 97 của Bộ luật này."
            if change == "clause_range"
            else "Sửa đổi khoản 4 Điều 97 của Bộ luật này."
            if change == "unquoted_amendment"
            else "Theo khoản 4 Điều 97 của Bộ luật này."
        )
    )
    units, versions, identities, documents, _nodes = _fixture(text)
    if change == "amending_title":
        documents["document:1"]["title"] = "Luật sửa đổi Bộ luật Lao động"
    elif change == "different_artifact":
        documents["document:1"]["artifact_id"] = "other-artifact"
    facts, ledger = resolve_provision_references(units, versions, identities, documents)
    assert not facts and ledger


@pytest.mark.parametrize("change", ["target", "number", "binding", "normative", "text"])
def test_consumer_rejects_tampered_target_even_with_valid_source_span(change):
    units, versions, _identities, _documents, nodes = _fixture()
    edges, _ = _content_provision_reference_edges(units, versions, nodes, "snapshot:test")
    edge = deepcopy(edges[0])
    if change == "target":
        edge["target_entity_id"] = "provision:97"
    elif change == "number":
        edge["reference_target_binding"]["target_number"] = "99/2020/QH14"
    elif change == "binding":
        edge["reference_target_binding"]["target_structure_binding"]["source_content_sha256"] = (
            "f" * 64
        )
    elif change == "normative":
        edge["normative_graph_eligible"] = True
    else:
        edge["source_span_text"] = "Điều 97 của Bộ luật này"
    assert not _content_semantic_source_proof_ok(edge, nodes)


def test_target_without_source_structure_binding_stays_unresolved():
    units, versions, _identities, _documents, nodes = _fixture()
    nodes[("PROVISION_IDENTITY", "provision:97.4")].pop("source_structure_binding")
    edges, ledger = _content_provision_reference_edges(units, versions, nodes, "snapshot:test")
    assert not edges
    assert ledger[0]["reason"] == "REFERENCE_TARGET_SOURCE_BINDING_MISSING"
