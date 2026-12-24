"""Hồi quy kiểm nguồn và consumer tại bước 4, không dựng interval."""

import hashlib
import json

import pytest

from labor_law_rag.cross_document.domain_relations import _decision
from labor_law_rag.cross_document.source_verification import (
    _action_consumers,
    _body_evidence,
    _dependency_consumers,
    _metadata_evidence,
)


def _source(tmp_path):
    text = "Theo Luật số 45/2019/QH14."
    path = tmp_path / "source.json"
    path.write_text(
        json.dumps({"data": {"id": "1", "documentContent": {"content": f"<p>{text}</p>"}}})
    )
    locator = "$.data.documentContent.content.html_elements[0]"
    node = {
        "artifact_id": "raw",
        "source_locator": locator,
        "direct_content": text,
        "source_content_sha256": "bound-node",
        "direct_content_segments": [
            {
                "start": 0,
                "end": len(text),
                "locator": locator,
                "source_start": 0,
                "source_end": len(text),
            }
        ],
    }
    start = text.index("45/")
    candidate = {
        "artifact_id": "raw",
        "artifact_locator": locator,
        "source_span_start": start,
        "source_span_end": start + len("45/2019/QH14"),
        "source_span_text": "45/2019/QH14",
        "source_content_hash": "bound-node",
        "direct_content_hash": hashlib.sha256(text.encode()).hexdigest(),
    }
    record = {
        "artifact_id": "raw",
        "storage_path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    return candidate, node, record


def test_dependency_reference_is_bound_to_raw_segment(tmp_path):
    candidate, node, record = _source(tmp_path)
    evidence = _body_evidence(candidate, node, record, {})
    assert evidence[0]["source_span_text"] == "45/2019/QH14"
    assert evidence[0]["context_relation_type"] == "REFERENCES"
    assert evidence[0]["source_span_segments"][0]["source_start"] == candidate["source_span_start"]


def test_dependency_span_does_not_accept_same_number_elsewhere_in_raw(tmp_path):
    candidate, node, record = _source(tmp_path)
    path = tmp_path / "source.json"
    path.write_text(
        json.dumps(
            {
                "data": {
                    "id": "1",
                    "documentContent": {
                        "content": "<p>Theo Luật số 99/2019/QH14.</p><p>45/2019/QH14</p>"
                    },
                }
            }
        )
    )
    record["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="differs from raw"):
        _body_evidence(candidate, node, record, {})


@pytest.mark.parametrize("change", [{"source_span_end": 999}, {"direct_content_hash": "stale"}])
def test_dependency_rejects_stale_producer_content(tmp_path, change):
    candidate, node, record = _source(tmp_path)
    with pytest.raises(ValueError, match="provenance mismatch"):
        _body_evidence(candidate | change, node, record, {})


def test_metadata_amendment_does_not_promote_a_bare_reference(tmp_path):
    _, _, record = _source(tmp_path)
    evidence = _metadata_evidence(
        {"number_normalized": "45/2019/QH14"}, {"external_id": "1"}, record, {}
    )
    status, verified, selected = _decision(
        {"endpoint_resolution_status": "RESOLVED_EXTERNAL_ALIAS", "relation_type_raw": 10},
        evidence,
        [],
    )
    assert verified and status == "VERIFIED_SOURCE_SPAN_TYPE_CORRECTED"
    assert selected is not None
    assert selected["context_relation_type"] == "REFERENCES"


def _target():
    return {
        "target_document_id": "target-doc",
        "resolution_status": "EXACT_UNIQUE",
        "parsed_references": [{"source_node_candidate_ids": ["target-node"]}],
        "addition_anchors": [],
    }


def test_action_in_dependency_document_does_not_keep_unrelated_outside_target():
    row = _action_consumers(
        {"asserting_node_candidate_id": "source"},
        {"decision": "VERIFIED"},
        [_target()],
        {"source": set(), "target-node": set()},
    )
    assert row["processing_required"] is False
    assert row["processing_reason"] == "OUT_OF_SCOPE_NO_REQUIRED_CONSUMER"


@pytest.mark.parametrize("role", ["C1", "B0"])
def test_action_preserves_exact_consumer_without_promoting_b0_to_c1(role):
    row = _action_consumers(
        {"asserting_node_candidate_id": "source"},
        {"decision": "VERIFIED"},
        [_target()],
        {"source": set(), "target-node": {role}},
    )
    assert row["consumers"] == [role]
    assert row["processing_required"] is True


@pytest.mark.parametrize(
    "decision,status", [("NEEDS_SOURCE", "EXACT_UNIQUE"), ("VERIFIED", "PARTIAL_EXACT_MATCH")]
)
def test_incomplete_action_or_scope_cannot_be_excluded(decision, status):
    row = _action_consumers(
        {"asserting_node_candidate_id": "source"},
        {"decision": decision},
        [_target() | {"resolution_status": status}],
        {"source": set(), "target-node": set()},
    )
    assert row["processing_required"] is True
    assert row["consumer_resolution_status"] == "UNKNOWN"


@pytest.mark.parametrize("source_role", [set(), {"C1"}, {"B0", "C1"}])
def test_resolved_outside_target_does_not_inherit_source_domain(source_role):
    row = _action_consumers(
        {"asserting_node_candidate_id": "source"},
        {"decision": "VERIFIED"},
        [_target()],
        {"source": source_role, "target-node": set()},
    )
    assert row["consumers"] == sorted(source_role & {"B0"})


def test_unknown_dependency_and_incoming_change_keep_affected_consumers():
    assert _dependency_consumers({"UNKNOWN"}, {"OUT_OF_SCOPE"}, "REFERENCES") == ["C1"]
    assert _dependency_consumers({"OUT_OF_SCOPE"}, {"HDLD_LIFECYCLE"}, "AMENDS") == ["B0", "C1"]
    assert _dependency_consumers({"OUT_OF_SCOPE"}, {"HDLD_LIFECYCLE"}, None) == ["B0", "C1"]
    assert _dependency_consumers({"OUT_OF_SCOPE"}, {"HDLD_LIFECYCLE"}, "REFERENCES") == []


@pytest.mark.parametrize(
    "changed",
    [
        None,
        "adjudication_queue",
        "adjudication_adjudications.jsonl",
        "structure_candidates",
        "structure_status",
        "identity_documents",
        "relations",
    ],
)
def test_target_lineage_rejects_same_catalog_with_different_upstream(tmp_path, changed):
    from labor_law_rag.cross_document.source_verification import _verify_target_lineage

    for name in ("adjudication", "structure", "identity", "relations", "scope"):
        (tmp_path / name).mkdir()
    queue = tmp_path / "adjudication/priority_review_queue.jsonl"
    files = {
        "adjudication_queue": queue,
        "adjudication_adjudications.jsonl": tmp_path / "adjudication/adjudications.jsonl",
        "structure_candidates": tmp_path / "structure/structure_candidates.jsonl",
        "structure_status": tmp_path / "structure/document_parse_status.jsonl",
        "identity_documents": tmp_path / "identity/documents.jsonl",
        "relations": tmp_path / "relations/document_relation_candidates.jsonl",
    }
    for key, path in files.items():
        path.write_text(key)
    run = {
        "catalog_sha256": "same-catalog",
        "inputs": {
            key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in files.items()
        },
    }
    if changed:
        files[changed].write_text("new run with same catalog")
    args = (
        run,
        queue,
        *(
            tmp_path / name
            for name in ("adjudication", "structure", "identity", "relations", "scope")
        ),
    )
    if changed:
        with pytest.raises(ValueError, match=changed.replace(".", r"\.")):
            _verify_target_lineage(*args)
    else:
        _verify_target_lineage(*args)


@pytest.mark.parametrize("complete", [True, False])
def test_document_and_aggregate_scopes_retain_actual_node_consumers(complete):
    target = _target() | {
        "resolution_status": "EXACT_DOCUMENT_SCOPE",
        "parsed_references": [],
        "scope_node_candidate_ids": ["target-node"],
        "reference_scope_complete": complete,
    }
    result = _action_consumers(
        {"asserting_node_candidate_id": "source"},
        {"decision": "VERIFIED"},
        [target],
        {"source": set(), "target-node": {"B0"}},
    )
    assert result["consumer_resolution_status"] == ("RESOLVED" if complete else "UNKNOWN")
    assert result["consumers"] == (["B0"] if complete else ["B0", "C1"])


@pytest.mark.parametrize("target_nodes", [[], ["missing"]])
def test_missing_target_node_proof_keeps_unknown_consumers(target_nodes):
    target = _target() | {"parsed_references": [{"source_node_candidate_ids": target_nodes}]}
    row = _action_consumers(
        {"asserting_node_candidate_id": "source"},
        {"decision": "VERIFIED"},
        [target],
        {"source": {"C1"}},
    )
    assert row["consumers"] == ["B0", "C1"]
    assert row["consumer_resolution_status"] == "UNKNOWN"


def test_multi_target_action_keeps_c1_only_for_affected_target_branch():
    item = {"asserting_node_candidate_id": "source"}
    decision = {"decision": "VERIFIED"}
    outside = _target()
    core = _target() | {"parsed_references": [{"source_node_candidate_ids": ["core"]}]}
    nodes = {"source": set(), "target-node": set(), "core": {"C1"}}
    assert _action_consumers(item, decision, [outside, core], nodes)["consumers"] == ["C1"]
    assert _action_consumers(item, decision, [outside], nodes)["consumers"] == []
    assert _action_consumers(item, decision, [core], nodes)["consumers"] == ["C1"]
