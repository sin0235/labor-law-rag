"""Giữ heading và lời dẫn đúng nguồn, không lấy toàn văn hậu duệ làm context."""

import copy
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
        "node_candidate_id": "chapter",
        "document_id": "doc",
        "artifact_id": "a",
        "source_content_sha256": "b" * 64,
        "source_locator": "source[1]",
        "source_element_indexes": [1],
        "heading_text": "Chương III",
        "direct_content": text,
        "direct_content_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "direct_content_element_indexes": [2],
        "direct_content_segments": [
            {
                "start": 0,
                "end": len(text),
                "element_index": 2,
                "locator": "source[2]",
                "source_start": 0,
                "source_end": len(text),
            }
        ],
    }


def provenance():
    return {"artifact_id": "a", "artifact_sha256": "a" * 64, "source_content_hash": "b" * 64}


def test_context_keeps_semantic_title_in_direct_content_with_exact_source_segments():
    parts = source_structure_context(source_node(), provenance(), "Quyền giao kết hợp đồng.")
    assert [part["text"] for part in parts] == ["Chương III", "HỢP ĐỒNG LAO ĐỘNG"]
    assert parts[1]["source_segments"] == [
        {"start": 0, "end": 17, "locator": "source[2]", "source_start": 0, "source_end": 17}
    ]
    assert all(part["artifact_sha256"] == "a" * 64 for part in parts)


@pytest.mark.parametrize(
    "field,value", [("artifact_id", "other"), ("source_content_hash", "c" * 64)]
)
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
    unit = _unit(
        source_type="PROVISION_VERSION",
        source_id="v1",
        unit_type="PROVISION_VERSION",
        header_lines=["[DOCUMENT] D"],
        text_raw="Nội dung đích.",
        provenance=provenance(),
        temporal={"start_bound_state": "UNKNOWN", "end_bound_state": "CONFLICT"},
        snapshot_cutoff="2026-09-04",
        verification_status="CANDIDATE_TRANSITION_UNRESOLVED",
        normative_retrieval_eligible=False,
    )
    provision = {"source_node_candidate_id": "chapter", "document_id": "doc"}
    enriched = with_source_structure_context(unit, provision, {"chapter": node})
    for key in (
        "unit_id",
        "source_entity_id",
        "text_raw",
        "provenance",
        "temporal",
        "normative_retrieval_eligible",
        "verification_status",
    ):
        assert enriched[key] == unit[key]
    assert "HỢP ĐỒNG LAO ĐỘNG" in enriched["retrieval_text"]
    assert enriched["content_hash"] != unit["content_hash"]
    assert with_source_structure_context(enriched, provision, {"chapter": node}) == enriched


@pytest.mark.parametrize("field_target", [False, True])
def test_form_does_not_inherit_another_forms_body_from_appendix(field_target):
    previous_form = "THÔNG TIN VỀ VIỆC THÔNG BÁO TÌM KIẾM VIỆC LÀM HẰNG THÁNG"
    appendix = source_node() | {
        "node_candidate_id": "appendix",
        "heading_text": "PHỤ LỤC",
        "structure_path": ["APPENDIX:A"],
        "direct_content": previous_form,
        "direct_content_sha256": hashlib.sha256(previous_form.encode()).hexdigest(),
        "direct_content_segments": [
            {
                "start": 0,
                "end": len(previous_form),
                "element_index": 2,
                "locator": "source[2]",
                "source_start": 0,
                "source_end": len(previous_form),
            }
        ],
    }
    form = source_node() | {
        "node_candidate_id": "form",
        "parent_node_candidate_id": "appendix",
        "structure_path": ["APPENDIX:A", "FORM:08"],
        "heading_text": "Mẫu số 08",
        "direct_content": None,
    }
    structures = {"appendix": appendix, "form": form}
    target = "form"
    if field_target:
        structures["field"] = form | {
            "node_candidate_id": "field",
            "parent_node_candidate_id": "form",
            "structure_path": ["APPENDIX:A", "FORM:08", "FORM_FIELD:1"],
            "heading_text": "Họ và tên",
        }
        target = "field"
    unit = _unit(
        source_type="PROVISION_VERSION",
        source_id="v1",
        unit_type="PROVISION_VERSION",
        header_lines=["[DOCUMENT] D"],
        text_raw="Đề nghị không hưởng trợ cấp thất nghiệp.",
        provenance=provenance(),
        temporal={"end_bound_state": "UNKNOWN"},
        snapshot_cutoff="2026-09-04",
        verification_status="CANDIDATE_TRANSITION_UNRESOLVED",
        normative_retrieval_eligible=False,
    )
    before = copy.deepcopy(structures)
    provision = {"source_node_candidate_id": target, "document_id": "doc"}
    enriched = with_source_structure_context(unit, provision, structures)
    assert previous_form not in enriched["retrieval_text"]
    assert "PHỤ LỤC\nMẫu số 08" in enriched["context_header"]
    assert enriched["text_raw"] == unit["text_raw"]
    assert enriched["temporal"] == {"end_bound_state": "UNKNOWN"}
    assert structures == before
    assert with_source_structure_context(enriched, provision, structures) == enriched


def test_article_chapeau_is_kept_for_a_clause():
    article = source_node() | {
        "structure_path": ["ARTICLE:1"],
        "heading_text": "Điều 1. Phạm vi áp dụng",
    }
    clause = source_node() | {
        "node_candidate_id": "clause",
        "parent_node_candidate_id": "chapter",
        "structure_path": ["ARTICLE:1", "CLAUSE:1"],
        "heading_text": "1.",
        "direct_content": None,
    }
    unit = _unit(
        source_type="PROVISION_VERSION",
        source_id="v1",
        unit_type="PROVISION_VERSION",
        header_lines=["[DOCUMENT] D"],
        text_raw="Quyền giao kết hợp đồng.",
        provenance=provenance(),
        temporal={},
        snapshot_cutoff="2026-09-04",
        verification_status="CANDIDATE_TRANSITION_UNRESOLVED",
        normative_retrieval_eligible=False,
    )
    enriched = with_source_structure_context(
        unit,
        {
            "source_node_candidate_id": "clause",
            "document_id": "doc",
        },
        {"chapter": article, "clause": clause},
    )
    assert [part["text"] for part in enriched["structural_context_sources"]] == [
        "Điều 1. Phạm vi áp dụng",
        "HỢP ĐỒNG LAO ĐỘNG",
    ]


def test_refresh_cannot_drop_missing_ancestor_when_other_context_survives():
    parent = source_node() | {
        "node_candidate_id": "parent",
        "node_type": "ARTICLE",
        "label_raw": "1",
        "structure_path": ["ARTICLE:1"],
        "heading_text": "Điều 1. Điều kiện áp dụng",
        "direct_content": None,
    }
    child = source_node() | {
        "node_candidate_id": "child",
        "parent_node_candidate_id": "parent",
        "node_type": "CLAUSE",
        "label_raw": "1",
        "structure_path": ["ARTICLE:1", "CLAUSE:1"],
        "heading_text": "1. Thời gian đóng bảo hiểm",
        "direct_content": None,
    }
    unit = _unit(
        source_type="PROVISION_VERSION",
        source_id="v1",
        unit_type="PROVISION_VERSION",
        header_lines=["[DOCUMENT] D"],
        text_raw="Đủ 6 tháng.",
        provenance=provenance(),
        temporal={},
        snapshot_cutoff="2026-09-04",
        verification_status="CANDIDATE",
        normative_retrieval_eligible=False,
    )
    provision = {"source_node_candidate_id": "child", "document_id": "doc"}
    structures = {"parent": parent, "child": child}
    enriched = with_source_structure_context(unit, provision, structures)
    assert len(enriched["structural_context_sources"]) == 2
    assert with_source_structure_context(enriched, provision, structures) == enriched
    with pytest.raises(ValueError, match="binding nguồn"):
        with_source_structure_context(enriched, provision, {"child": child})


@pytest.mark.parametrize(
    "kind,label,marker",
    [
        ("ARTICLE", "10", "Điều 10. -"),
        ("CLAUSE", "1", "1."),
        ("CLAUSE", "3a", "3a)"),
        ("CLAUSE", "2.1", "2.1."),
        ("POINT", "đ", "đ)"),
    ],
)
def test_numbered_heading_does_not_repeat_body_but_keeps_child_chapeau(kind, label, marker):
    sentence = "Người lao động phải tham gia bảo hiểm thất nghiệp khi làm việc như sau:"
    node = source_node() | {
        "node_type": kind,
        "label_raw": label,
        "heading_text": f"{marker} {sentence}",
        "direct_content": None,
    }
    body = sentence + " Hợp đồng lao động không xác định thời hạn."
    assert source_structure_context(node, provenance(), body) == []
    assert [
        part["text"]
        for part in source_structure_context(
            node,
            provenance(),
            "Hợp đồng lao động không xác định thời hạn.",
        )
    ] == [node["heading_text"]]
    assert [
        part["text"]
        for part in source_structure_context(
            node | {"label_raw": "other"},
            provenance(),
            body,
        )
    ] == [node["heading_text"]]
    with pytest.raises(ValueError, match="locator"):
        source_structure_context(node | {"source_locator": None}, provenance(), body)


@pytest.mark.parametrize(
    "kind,label,marker",
    [
        ("ARTICLE", "10", "Điều 10. -"),
        ("CLAUSE", "1", "1."),
    ],
)
def test_refresh_can_remove_last_redundant_heading_only_with_its_source_binding(
    kind, label, marker
):
    first = "Người lao động phải giao kết hợp đồng lao động."
    body = first + " Hợp đồng được lập thành văn bản."
    node = source_node() | {
        "node_type": kind,
        "label_raw": label,
        "structure_path": [f"{kind}:{label}"],
        "heading_text": marker + " " + first,
        "direct_content": None,
    }
    unit = _unit(
        source_type="PROVISION_VERSION",
        source_id="v1",
        unit_type="PROVISION_VERSION",
        header_lines=["[DOCUMENT] D", f"[STRUCTURE] {kind}:{label}"],
        text_raw=body,
        provenance=provenance(),
        temporal={"end_bound_state": "UNKNOWN"},
        snapshot_cutoff="2026-09-04",
        verification_status="CANDIDATE_TRANSITION_UNRESOLVED",
        normative_retrieval_eligible=False,
    )
    provision = {"source_node_candidate_id": "chapter", "document_id": "doc"}
    # Tái hiện unit cũ trước khi phân biệt nội dung heading với nhãn đánh số.
    legacy_node = {k: v for k, v in node.items() if k != "node_type"}
    old = with_source_structure_context(unit, provision, {"chapter": legacy_node})
    assert old["retrieval_text"].count(first) == 2
    fixed = with_source_structure_context(old, provision, {"chapter": node})
    assert fixed["retrieval_text"].count(first) == 1
    assert "[STRUCTURAL_CONTEXT]" not in fixed["context_header"]
    assert fixed["structural_context_sources"] == []
    for key in unit.keys() - {
        "content_hash",
        "retrieval_text",
        "context_header",
        "chunker_version",
    }:
        assert fixed[key] == unit[key]
    assert with_source_structure_context(fixed, provision, {"chapter": node}) == fixed
    for structures in ({}, {"chapter": node | {"artifact_id": "other"}}):
        with pytest.raises(ValueError, match="binding nguồn"):
            with_source_structure_context(old, provision, structures)
    lost_ancestor = copy.deepcopy(old)
    lost_ancestor["structural_context_sources"][0]["node_candidate_id"] = "missing-parent"
    with pytest.raises(ValueError, match="binding nguồn"):
        with_source_structure_context(lost_ancestor, provision, {"chapter": node})
