"""Giữ heading và lời dẫn đúng nguồn, không lấy toàn văn hậu duệ làm context."""

import hashlib

import pytest

from labor_law_rag.chunking.logical_units import (
    _unit,
    source_structure_context,
    with_source_structure_context,
)


def source_node():
    text = "HỢP ĐỒNG LAO ĐỘNG"
    return {
        "node_candidate_id": "chapter", "document_id": "doc", "artifact_id": "a",
        "source_content_sha256": "b" * 64, "source_locator": "source[1]",
        "source_element_indexes": [1], "heading_text": "Chương III",
        "direct_content": text, "direct_content_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "direct_content_element_indexes": [2],
        "direct_content_segments": [{"start": 0, "end": len(text), "element_index": 2,
                                     "locator": "source[2]", "source_start": 0, "source_end": len(text)}],
    }


def provenance():
    return {"artifact_id": "a", "artifact_sha256": "a" * 64, "source_content_hash": "b" * 64}


def test_context_keeps_semantic_title_in_direct_content_with_exact_source_segments():
    parts = source_structure_context(source_node(), provenance(), "Quyền giao kết hợp đồng.")
    assert [part["text"] for part in parts] == ["Chương III", "HỢP ĐỒNG LAO ĐỘNG"]
    assert parts[1]["source_segments"] == [{"start": 0, "end": 17, "locator": "source[2]",
                                           "source_start": 0, "source_end": 17}]
    assert all(part["artifact_sha256"] == "a" * 64 for part in parts)


@pytest.mark.parametrize("field,value", [("artifact_id", "other"), ("source_content_hash", "c" * 64)])
def test_context_cannot_cross_source_snapshot(field, value):
    source = provenance() | {field: value}
    assert source_structure_context(source_node(), source, "Nội dung đích.") == []


@pytest.mark.parametrize("tamper", ["hash", "segments", "element_indexes"])
def test_direct_context_requires_matching_hash_and_complete_segment_mapping(tamper):
    node = source_node()
    if tamper == "hash":
        node["direct_content_sha256"] = "0" * 64
    elif tamper == "segments":
        node["direct_content_segments"][0]["end"] -= 1
        node["direct_content_segments"][0]["source_end"] -= 1
    else:
        node["direct_content_element_indexes"] = [3]
    with pytest.raises(ValueError):
        source_structure_context(node, provenance(), "Nội dung đích.")


def test_context_does_not_repeat_source_already_contained_in_target():
    node = source_node()
    body = node["heading_text"] + " " + node["direct_content"] + " Nội dung đích."
    assert source_structure_context(node, provenance(), body) == []


def test_context_does_not_substitute_target_with_a_larger_parent_text():
    node = source_node()
    assert source_structure_context(node, provenance(), "HỢP ĐỒNG") == [
        source_structure_context(node | {"direct_content": None}, provenance(), "HỢP ĐỒNG")[0]
    ]


def test_context_deduplicates_heading_already_in_direct_source_text():
    node = source_node()
    node["heading_text"] = "HỢP ĐỒNG"
    parts = source_structure_context(node, provenance(), "Nội dung đích.")
    assert len(parts) == 1 and parts[0]["kind"] == "DIRECT_CONTENT"


def test_context_rejects_non_text_direct_content_before_containment_check():
    with pytest.raises(ValueError, match="phải là text"):
        source_structure_context(source_node() | {"direct_content": 42}, provenance(), "Nội dung.")


def test_context_transform_preserves_raw_identity_and_temporal_and_is_idempotent():
    node = source_node() | {"structure_path": ["CHAPTER:III"]}
    unit = _unit(source_type="PROVISION_VERSION", source_id="v1", unit_type="PROVISION_VERSION",
                 header_lines=["[DOCUMENT] D"], text_raw="Nội dung đích.", provenance=provenance(),
                 temporal={"start_bound_state": "UNKNOWN", "end_bound_state": "CONFLICT"},
                 snapshot_cutoff="2026-09-04", verification_status="CANDIDATE_TRANSITION_UNRESOLVED",
                 normative_retrieval_eligible=False)
    provision = {"source_node_candidate_id": "chapter", "document_id": "doc"}
    enriched = with_source_structure_context(unit, provision, {"chapter": node})
    for key in ("unit_id", "source_entity_id", "text_raw", "provenance", "temporal",
                "normative_retrieval_eligible", "verification_status"):
        assert enriched[key] == unit[key]
    assert "HỢP ĐỒNG LAO ĐỘNG" in enriched["retrieval_text"]
    assert enriched["content_hash"] != unit["content_hash"]
    assert with_source_structure_context(enriched, provision, {"chapter": node}) == enriched
