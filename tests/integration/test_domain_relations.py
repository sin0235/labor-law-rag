import hashlib
import inspect
import json

import pytest

from labor_law_rag.cross_document.domain_relations import (
    _bind_source_version,
    _decision,
    _elements_and_preamble,
    _inherited_element_contexts,
    _load_relation_review_decisions,
    _manual_source_evidence,
    _preamble_title_date_evidence,
    _relation_context_kind,
    _slice_name,
    _source_aligned_actions,
    _title_guidance_evidence,
    _title_reference_evidence,
    review_domain_relations,
)


def test_causal_source_binding_ignores_wrong_metadata_type_but_requires_exact_node():
    evidence = {
        "context_relation_type": "AMENDS",
        "artifact_id": "raw",
        "artifact_locator": "node:7",
        "legal_basis_provision_id": "source",
    }
    action = {
        "action_type": "AMEND",
        "artifact_id": "raw",
        "artifact_locator": "node:7",
        "asserted_by_provision_id": "source",
    }
    assert _source_aligned_actions([action], evidence) == [action]
    for field, value in [
        ("artifact_locator", "node:8"),
        ("artifact_id", "other"),
        ("asserted_by_provision_id", "other"),
        ("action_type", "REPEAL"),
    ]:
        assert _source_aligned_actions([action | {field: value}], evidence) == []
    assert (
        _source_aligned_actions([action], evidence | {"context_relation_type": "REFERENCES"}) == []
    )
    assert _source_aligned_actions([action], None) == []


def test_domain_relation_review_accepts_shared_review_resolution_path():
    assert "review_resolution_path" in inspect.signature(review_domain_relations).parameters


@pytest.mark.parametrize(
    ("suffix", "expected"),
    [
        ("kể từ ngày Thông tư này có hiệu lực.", True),
        ("kể từ ngày 01 tháng 7 năm 2024.", True),
        ("kể từ ngày 01 tháng 8 năm 2024.", False),
        ("kể từ ngày 31/02/2024.", False),
        (".", False),
    ],
)
def test_passive_cessation_date_is_bound_after_verb(suffix, expected):
    from labor_law_rag.cross_document.domain_relations import _cessation_date_aligned

    candidate = {
        "source_context": "Thông tư số 01/2023 ngày 01 tháng 8 năm 2024 hết hiệu lực " + suffix
    }
    action = {"effective_date": "2024-07-01", "effective_date_bound_state": "KNOWN"}
    assert _cessation_date_aligned(candidate, action) is expected
    assert not _cessation_date_aligned(
        candidate, action | {"effective_date_bound_state": "UNKNOWN"}
    )


def test_source_action_binding_does_not_require_successor_but_keeps_exact_span():
    from labor_law_rag.cross_document.domain_relations import _source_verified_actions_at_span

    action = {
        "action_id": "action",
        "action_type": "AMEND",
        "artifact_id": "artifact",
        "artifact_locator": "node-1",
        "asserted_by_provision_id": "provision",
        "verification_status": "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED",
        "effective_date_bound_state": "KNOWN",
        "effective_date": "2020-01-01",
        "creates_version_id": None,
        "ends_version_id": None,
    }
    evidence = {
        "context_relation_type": "AMENDS",
        "artifact_id": "artifact",
        "artifact_locator": "node-1",
        "legal_basis_provision_id": None,
    }
    assert _source_verified_actions_at_span([action], evidence) == [action]
    addition = action | {"action_type": "ADD"}
    assert _source_verified_actions_at_span([addition], evidence) == [addition]
    replacement = action | {"action_type": "REPLACE"}
    lexical_tree = {"provision": {"heading_text": '3. Thay thế cụm từ "cũ" bằng "mới"'}}
    exact_evidence = evidence | {"legal_basis_provision_id": "provision"}
    assert _source_verified_actions_at_span([replacement], exact_evidence, lexical_tree) == [
        replacement
    ]
    assert _source_verified_actions_at_span([replacement], evidence, lexical_tree) == [replacement]
    assert not _source_verified_actions_at_span(
        [replacement], evidence | {"artifact_locator": "other"}, lexical_tree
    )
    assert not _source_verified_actions_at_span(
        [replacement], evidence | {"legal_basis_provision_id": "other"}, lexical_tree
    )
    assert (
        _source_verified_actions_at_span(
            [replacement],
            exact_evidence,
            {"provision": {"heading_text": "Thay thế Nghị định số 1/2020/NĐ-CP"}},
        )
        == []
    )
    parent_evidence = evidence | {
        "artifact_locator": "parent-node",
        "legal_basis_provision_id": "parent",
    }
    tree = {"provision": {"parent_id": "parent"}, "parent": {"parent_id": None}}
    assert _source_verified_actions_at_span([action], parent_evidence, tree) == [action]
    declaration = evidence | {
        "artifact_locator": "preamble",
        "source_evidence_kind": "DOCUMENT_PREAMBLE",
        "source_span_text": "Quốc hội ban hành Luật sửa đổi, bổ sung một số điều của Luật Bảo hiểm y tế.",
    }
    assert _source_verified_actions_at_span([action], declaration, tree) == [action]
    title = declaration | {"source_span_text": "SỬA ĐỔI ĐIỀU 12 NGHỊ ĐỊNH SỐ 21/2016/NĐ-CP"}
    assert _source_verified_actions_at_span([action], title, tree) == [action]
    assert _source_verified_actions_at_span(
        [action], title | {"source_span_text": "——Sưa đổi, bổ sung một số điều"}, tree
    ) == [action]
    assert (
        _source_verified_actions_at_span(
            [action], title | {"source_span_text": "Nghị định sửa đổi Điều 12"}, tree
        )
        == []
    )
    assert (
        _source_verified_actions_at_span(
            [action], declaration | {"source_evidence_kind": "DOCUMENT_BODY_REFERENCE"}, tree
        )
        == []
    )
    assert (
        _source_verified_actions_at_span(
            [action], declaration | {"source_span_text": "Căn cứ Luật sửa đổi, bổ sung"}, tree
        )
        == []
    )
    header = parent_evidence | {
        "legal_basis_provision_id": None,
        "source_span_text": "Điều 2. Sửa đổi Thông tư số 19/2016/TT-BLĐTBXH như sau:",
    }
    header_tree = tree | {"parent": {"parent_id": None, "heading_text": header["source_span_text"]}}
    assert _source_verified_actions_at_span([action], header, header_tree) == [action]
    own_heading = evidence | {
        "artifact_locator": "article-heading",
        "legal_basis_provision_id": "provision",
        "source_span_text": header["source_span_text"],
    }
    own_tree = {"provision": {"parent_id": None, "heading_text": header["source_span_text"]}}
    assert _source_verified_actions_at_span([action], own_heading, own_tree) == [action]
    assert _source_verified_actions_at_span(
        [action], own_heading | {"legal_basis_provision_id": None}, own_tree
    ) == [action]
    assert (
        _source_verified_actions_at_span(
            [action], own_heading | {"source_span_text": "Điều khác"}, own_tree
        )
        == []
    )
    assert (
        _source_verified_actions_at_span(
            [action], header | {"source_span_text": "Điều khác"}, header_tree
        )
        == []
    )
    assert (
        _source_verified_actions_at_span(
            [action], parent_evidence, {"provision": {"parent_id": "other"}}
        )
        == []
    )
    for changed in (
        {"artifact_locator": "node-2"},
        {"context_relation_type": "REFERENCES"},
        {"legal_basis_provision_id": "other"},
    ):
        assert _source_verified_actions_at_span([action], evidence | changed) == []
    assert (
        _source_verified_actions_at_span(
            [action | {"effective_date_bound_state": "UNKNOWN"}], evidence
        )
        == []
    )


def test_list_action_binding_requires_verified_parent_item_source_locator():
    from labor_law_rag.cross_document.domain_relations import _source_verified_actions_at_span

    action = {
        "action_id": "action",
        "action_type": "REPEAL",
        "artifact_id": "artifact",
        "artifact_locator": "parent",
        "asserted_by_provision_id": "provision",
        "verification_status": "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED",
        "effective_date_bound_state": "KNOWN",
        "effective_date": "2021-02-01",
        "document_list_operation": True,
        "source_list_item_locator": "child",
        "source_context_segments": [{"locator": "parent"}, {"locator": "child"}],
    }
    evidence = {
        "context_relation_type": "REPEALS",
        "artifact_id": "artifact",
        "artifact_locator": "child",
        "legal_basis_provision_id": None,
    }
    tree = {"provision": {"parent_id": None}}
    assert _source_verified_actions_at_span([action], evidence, tree) == [action]
    for changed in (
        {"source_list_item_locator": "other"},
        {"document_list_operation": False},
        {"source_context_segments": [{"locator": "parent"}]},
        {"verification_status": "CANDIDATE"},
    ):
        assert _source_verified_actions_at_span([action | changed], evidence, tree) == []


def test_amending_document_titles_do_not_create_new_legislative_commands():
    text = "Căn cứ Luật Bảo hiểm y tế số 25/2008/QH12; Luật sửa đổi, bổ sung một số điều của Luật Bảo hiểm y tế số 51/2024/QH15;"
    start = text.index("51/2024/QH15")
    assert _relation_context_kind(text, start, start + 12)[0] == "LEGAL_BASIS"
    text = "Thời giờ làm thêm được quy định tại Nghị định số 109/2002/NĐ-CP của Chính phủ sửa đổi, bổ sung một số điều của Nghị định số 195/CP."
    start = text.index("195/CP")
    assert _relation_context_kind(text, start, start + 6)[0] == "REFERENCES"


def test_nested_amending_laws_are_not_subjects_of_document_cessation():
    text = (
        "2. Luật Bảo hiểm xã hội số 58/2014/QH13 đã được sửa đổi, bổ sung một số điều "
        "theo Luật số 84/2015/QH13, Luật số 35/2018/QH14, Bộ luật số 45/2019/QH14 "
        "(sau đây gọi chung là Luật số 58/2014/QH13) và Nghị quyết số 93/2015/QH13 "
        "hết hiệu lực thi hành kể từ ngày Luật này có hiệu lực thi hành."
    )
    for number in ("84/2015/QH13", "35/2018/QH14", "45/2019/QH14"):
        start = text.index(number)
        assert _relation_context_kind(text, start, start + len(number))[0] == "REFERENCES"
    for number in ("58/2014/QH13", "93/2015/QH13"):
        start = text.index(number)
        assert _relation_context_kind(text, start, start + len(number))[0] == "REPEALS"


def test_external_relation_only_enters_when_directly_touching_core():
    assert _slice_name("external", "core", {"core"}, set()) == "DOMAIN_OTHER_BOUNDARY"
    assert _slice_name("core", "external", {"core"}, set()) == "DOMAIN_OTHER_BOUNDARY"
    assert _slice_name("external", "second-hop", {"core"}, {"external"}) is None


def test_source_span_binds_only_to_one_exact_provision_version():
    evidence = {
        "artifact_id": "artifact-1",
        "artifact_locator": "$.data.documentContent.content.html_elements[7]",
        "source_version_id": None,
    }
    version = {
        "provision_id": "provision-1",
        "version_id": "version-1",
        "content_hash": "hash-1",
    }

    bound = _bind_source_version(
        evidence,
        "document-1",
        {("document-1", "artifact-1", 7): [version]},
    )

    assert bound["source_version_id"] == "version-1"
    assert bound["source_version_content_hash"] == "hash-1"
    assert bound["source_version_binding_status"] == "EXACT_UNIQUE_SOURCE_ELEMENT"
    ambiguous = _bind_source_version(
        evidence,
        "document-1",
        {("document-1", "artifact-1", 7): [version, version | {"version_id": "version-2"}]},
    )
    assert ambiguous["source_version_id"] is None
    assert ambiguous["source_version_binding_status"] == "AMBIGUOUS_SOURCE_VERSION_MATCH"


def test_domain_relation_review_requires_exact_endpoint_span_and_type():
    text = "Căn cứ Luật số 12/2020/QH14. Thực hiện theo Nghị định số 34/2021/NĐ-CP."
    law_start = text.index("12/2020/QH14")
    decree_start = text.index("34/2021/NĐ-CP")
    assert _relation_context_kind(text, law_start, law_start + 13)[0] == "LEGAL_BASIS"
    assert _relation_context_kind(text, decree_start, decree_start + 15)[0] == "REFERENCES"
    incidental = "Mức lương làm căn cứ tính hưởng theo Nghị định số 34/2021/NĐ-CP."
    start = incidental.index("34/2021/NĐ-CP")
    assert _relation_context_kind(incidental, start, start + 15)[0] == "REFERENCES"
    details = "Thông tư này hướng dẫn thực hiện Nghị định số 34/2021/NĐ-CP."
    start = details.index("34/2021/NĐ-CP")
    assert _relation_context_kind(details, start, start + 15)[0] == "DETAILS_OR_GUIDES"
    quoted_title = (
        "Sửa tên Thông tư số 01/2020/TT-BNV hướng dẫn thực hiện theo Nghị định số 34/2021/NĐ-CP."
    )
    start = quoted_title.index("34/2021/NĐ-CP")
    assert _relation_context_kind(quoted_title, start, start + 15)[0] == "REFERENCES"
    wrong_endpoint = (
        "Thông tư này hướng dẫn thực hiện Nghị định số 12/2020/NĐ-CP và viện dẫn "
        "Nghị định số 34/2021/NĐ-CP."
    )
    start = wrong_endpoint.index("34/2021/NĐ-CP")
    assert _relation_context_kind(wrong_endpoint, start, start + 15)[0] == "REFERENCES"
    incidental_consolidation = "Công ty đã bị hợp nhất theo Nghị định số 34/2021/NĐ-CP."
    start = incidental_consolidation.index("34/2021/NĐ-CP")
    assert _relation_context_kind(incidental_consolidation, start, start + 15)[0] == "REFERENCES"
    incidental_explanation = "Giải thích thuật ngữ theo Nghị định số 34/2021/NĐ-CP."
    start = incidental_explanation.index("34/2021/NĐ-CP")
    assert _relation_context_kind(incidental_explanation, start, start + 15)[0] == "REFERENCES"
    assert _slice_name("domain", "boundary", {"domain"}, {"boundary"}) == (
        "DOMAIN_PRIORITY_BOUNDARY"
    )

    candidate = {
        "endpoint_resolution_status": "RESOLVED_EXTERNAL_ALIAS",
        "relation_type_raw": 3,
    }
    evidence = [{"context_relation_type": "LEGAL_BASIS"}]
    assert _decision(candidate, evidence, []) == (
        "VERIFIED_SOURCE_SPAN",
        True,
        evidence[0],
    )
    assert _decision(candidate | {"relation_type_raw": 9}, evidence, ["action-1"]) == (
        "VERIFIED_ACTION_BACKED",
        True,
        None,
    )
    assert _decision(candidate | {"endpoint_resolution_status": "UNRESOLVED"}, evidence, []) == (
        "NEEDS_ENDPOINT",
        False,
        None,
    )
    assert _decision(
        candidate
        | {
            "endpoint_resolution_status": "UNRESOLVED",
            "target_title_raw": "Luật Doanh nghiệp số 59/2020/QH14",
        },
        evidence,
        [],
    ) == ("NEEDS_ENDPOINT", False, None)
    assert _decision(
        candidate | {"relation_type_raw": 9},
        [{"context_relation_type": "REFERENCES"}],
        [],
    ) == ("VERIFIED_SOURCE_SPAN_TYPE_CORRECTED", True, {"context_relation_type": "REFERENCES"})


def test_domain_relation_review_can_read_legal_basis_only_from_document_preamble():
    content = (
        "<p>Căn cứ Nghị định số <em>145/2020/NĐ-CP</em>;</p>"
        '<p class="prov-article">Điều 1. Phạm vi điều chỉnh</p>'
        "<p>Căn cứ Nghị định số 115/2020/NĐ-CP.</p>"
    )

    elements, preamble_indexes = _elements_and_preamble(content)

    assert [item["text"] for item in elements] == [
        "Căn cứ Nghị định số 145/2020/NĐ-CP;",
        "Điều 1. Phạm vi điều chỉnh",
        "Căn cứ Nghị định số 115/2020/NĐ-CP.",
    ]
    assert preamble_indexes == {0}

    evidence = _preamble_title_date_evidence(
        {"relation_type_raw": 3},
        {
            "title": "Bộ luật Tố tụng dân sự số 92/2015/QH13",
            "number_normalized": "92/2015/QH13",
            "issue_date": "2015-11-25",
        },
        *_elements_and_preamble("<p>Căn cứ Bộ luật Tố tụng dân sự ngày 25 tháng 11 năm 2015;</p>"),
        {"artifact_id": "artifact-1"},
    )
    assert evidence is not None
    assert evidence["context_relation_type"] == "LEGAL_BASIS"
    assert evidence["source_evidence_kind"] == "DOCUMENT_PREAMBLE_TITLE_AND_ISSUE_DATE"

    title_evidence = _title_reference_evidence(
        {"relation_type_raw": 4},
        {
            "title": "Bộ luật Lao động số 45/2019/QH14",
            "number_normalized": "45/2019/QH14",
        },
        _elements_and_preamble(
            '<p class="prov-content">Thực hiện theo quy định của Bộ luật Lao động.</p>'
        )[0],
        {"artifact_id": "artifact-1"},
    )
    assert len(title_evidence) == 1
    assert title_evidence[0]["context_relation_type"] == "REFERENCES"

    guidance_evidence = _title_guidance_evidence(
        {"relation_type_raw": 9},
        {
            "title": "Bộ luật Tố tụng dân sự số 92/2015/QH13",
            "number_normalized": "92/2015/QH13",
        },
        _elements_and_preamble("<p>Nghị quyết này hướng dẫn thi hành Bộ luật Tố tụng dân sự.</p>")[
            0
        ],
        {"artifact_id": "artifact-1"},
    )
    assert len(guidance_evidence) == 1
    assert guidance_evidence[0]["context_relation_type"] == "DETAILS_OR_GUIDES"


def test_domain_relation_review_recognizes_direct_actions_without_historical_false_positives():
    amendment = (
        "Điều 74. Sửa đổi, bổ sung khoản 1 Điều 398 của Bộ luật Tố tụng dân sự số 92/2015/QH13"
    )
    start = amendment.index("92/2015/QH13")
    assert _relation_context_kind(amendment, start, start + 13)[0] == "AMENDS"

    enactment = (
        "Quốc hội ban hành Luật sửa đổi, bổ sung một số điều của Bộ luật Tố tụng "
        "dân sự số 92/2015/QH13 đã được sửa đổi theo Luật số 45/2019/QH14"
    )
    start = enactment.index("92/2015/QH13")
    assert _relation_context_kind(enactment, start, start + 13)[0] == "AMENDS"
    historical = enactment.index("45/2019/QH14")
    assert _relation_context_kind(enactment, historical, historical + 13)[0] == "REFERENCES"
    legal_basis = (
        "Căn cứ Luật Bảo hiểm xã hội số 58/2014/QH13 đã được sửa đổi, bổ sung "
        "một số điều theo Luật số 35/2018/QH14;"
    )
    start = legal_basis.index("35/2018/QH14")
    assert _relation_context_kind(legal_basis, start, start + 13)[0] == "LEGAL_BASIS"
    directive = (
        "Rà soát để bãi bỏ, sửa đổi, bổ sung, ban hành văn bản mới phù hợp với quy định "
        "của Bộ luật Tố tụng dân sự số 92/2015/QH13."
    )
    start = directive.index("92/2015/QH13")
    assert _relation_context_kind(directive, start, start + 13)[0] == "REFERENCES"

    repeal = "Nghị định số 82/2018/NĐ-CP hết hiệu lực kể từ ngày Nghị định này có hiệu lực."
    start = repeal.index("82/2018/NĐ-CP")
    end = start + len("82/2018/NĐ-CP")
    evidence = [{"context_relation_type": _relation_context_kind(repeal, start, end)[0]}]
    assert _decision(
        {
            "endpoint_resolution_status": "RESOLVED_EXTERNAL_ALIAS",
            "relation_type_raw": 12,
        },
        evidence,
        [],
    ) == ("VERIFIED_SOURCE_SPAN_TYPE_CORRECTED", True, evidence[0])

    guidance = "Hướng dẫn thi hành Bộ luật Tố tụng dân sự số 92/2015/QH13"
    start = guidance.index("92/2015/QH13")
    assert _relation_context_kind(guidance, start, start + 13)[0] == "DETAILS_OR_GUIDES"
    resolution = "Nghị quyết này hướng dẫn một số quy định tại Bộ luật số 92/2015/QH13."
    start = resolution.index("92/2015/QH13")
    assert _relation_context_kind(resolution, start, start + 13)[0] == "DETAILS_OR_GUIDES"


def test_domain_relation_review_inherits_repeal_only_to_direct_list_items():
    content = (
        '<p class="prov-clause">2. Các quy định sau đây hết hiệu lực thi hành:</p>'
        '<p class="prov-item">a) Điều 7 Nghị định số 104/2022/NĐ-CP;</p>'
        '<p class="prov-clause">3. Điều khoản chuyển tiếp.</p>'
        '<p class="prov-item">a) Thực hiện theo Nghị định số 104/2022/NĐ-CP.</p>'
    )
    elements, _ = _elements_and_preamble(content)

    assert _inherited_element_contexts(elements) == {1: "REPEALS"}


def test_domain_relation_review_decisions_are_snapshot_locked(tmp_path):
    path = tmp_path / "reviews.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "snapshot_cutoff": "2026-08-04",
                "catalog_sha256": "catalog-sha",
                "normative_graph_eligible": False,
                "decisions": [
                    {
                        "relation_candidate_id": "candidate-1",
                        "decision_status": "REVIEWED_OUT_RELATION_TYPE_FALSE_POSITIVE",
                        "source_external_id": "1",
                        "target_external_id": "2",
                        "relation_type_raw": 9,
                        "source_artifact_sha256": "artifact-sha",
                        "review_basis": "Toàn văn chỉ hỗ trợ quan hệ dẫn chiếu.",
                        "official_source_url": "https://vbpl.vn/source",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    decisions = _load_relation_review_decisions(path, "catalog-sha", "2026-08-04")

    assert decisions["candidate-1"]["relation_type_raw"] == 9


def test_positive_domain_relation_review_verifies_locked_source_span(tmp_path):
    span = "Căn cứ Hiến pháp nước Cộng hòa xã hội chủ nghĩa Việt Nam;"
    source = tmp_path / "source.json"
    source.write_text(
        json.dumps({"data": {"documentContent": {"content": f"<p>{span}</p>"}}}),
        encoding="utf-8",
    )
    review = {
        "relation_candidate_id": "candidate-1",
        "relation_type_raw": 3,
        "evidence_artifact_key": "vbpl-1-record",
        "evidence_artifact_sha256": "artifact-sha",
        "evidence_locator": "$.data.documentContent.content.html_elements[0]",
        "matched_text": "Căn cứ Hiến pháp",
        "source_span_text": span,
        "source_span_sha256": hashlib.sha256(span.encode()).hexdigest(),
        "verified_relation_type": "REFERENCES",
    }
    records = {
        "vbpl-1-record": {
            "artifact_id": "artifact-1",
            "sha256": "artifact-sha",
            "storage_path": source.as_posix(),
        }
    }

    records["vbpl-1-record"]["sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    review["evidence_artifact_sha256"] = records["vbpl-1-record"]["sha256"]
    evidence = _manual_source_evidence(review, records)

    assert evidence["context_relation_type"] == "REFERENCES"
    assert evidence["source_evidence_kind"] == "MANUAL_DIRECT_OFFICIAL_SOURCE"
    with pytest.raises(ValueError, match="stale relation evidence span"):
        _manual_source_evidence(review | {"source_span_text": "sai"}, records)


def test_positive_domain_relation_review_accepts_locked_html_title(tmp_path):
    span = "Văn bản hợp nhất số 11/VBHN-VPQH hợp nhất Bộ luật Tố tụng dân sự."
    source = tmp_path / "source.htm"
    source.write_text(f"<html><head><title>{span}</title></head></html>", encoding="utf-8")
    checksum = hashlib.sha256(source.read_bytes()).hexdigest()
    review = {
        "relation_candidate_id": "candidate-1",
        "relation_type_raw": 7,
        "evidence_artifact_key": "congbao-11-detail",
        "evidence_artifact_sha256": checksum,
        "evidence_locator": "html.title",
        "matched_text": "hợp nhất Bộ luật Tố tụng dân sự",
        "source_span_text": span,
        "source_span_sha256": hashlib.sha256(span.encode()).hexdigest(),
    }
    records = {
        "congbao-11-detail": {
            "artifact_id": "artifact-1",
            "sha256": checksum,
            "storage_path": source.as_posix(),
        }
    }

    evidence = _manual_source_evidence(review, records)

    assert evidence["artifact_locator"] == "html.title"
    assert evidence["context_relation_type"] == "CONSOLIDATES"


def test_positive_domain_relation_review_requires_schema_v2(tmp_path):
    decision = {
        "relation_candidate_id": "candidate-1",
        "decision_status": "VERIFIED_DIRECT_OFFICIAL_SOURCE",
        "source_external_id": "1",
        "target_external_id": "2",
        "relation_type_raw": 3,
        "source_artifact_sha256": "source-sha",
        "evidence_artifact_key": "vbpl-1-record",
        "evidence_artifact_sha256": "evidence-sha",
        "evidence_locator": "$.data.documentContent.content.html_elements[0]",
        "matched_text": "Hiến pháp",
        "source_span_text": "Căn cứ Hiến pháp;",
        "source_span_sha256": "span-sha",
        "target_artifact_sha256": "target-sha",
        "review_basis": "Nguồn trực tiếp và endpoint đã được khóa checksum.",
        "official_source_url": "https://vbpl.vn/source",
        "reviewed_at": "2026-08-09",
    }
    path = tmp_path / "reviews.json"
    root = {
        "schema_version": 2,
        "snapshot_cutoff": "2026-08-04",
        "catalog_sha256": "catalog-sha",
        "normative_graph_eligible": False,
        "decisions": [decision],
    }
    path.write_text(json.dumps(root), encoding="utf-8")

    assert _load_relation_review_decisions(path, "catalog-sha", "2026-08-04") == {
        "candidate-1": decision
    }
    path.write_text(json.dumps(root | {"schema_version": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid positive"):
        _load_relation_review_decisions(path, "catalog-sha", "2026-08-04")


def test_schema_v3_review_requires_complete_locked_source_queue(tmp_path):
    queue_dir = tmp_path / "domain-relations-v22"
    queue_dir.mkdir()
    queue_path = queue_dir / "priority_relation_review_queue.jsonl"
    queue_row = {
        "relation_candidate_id": "candidate-1",
        "source_external_id": "1",
        "target_external_id": "2",
        "relation_type_raw": 9,
        "relation_review_decision": "NEEDS_SOURCE_SPAN",
    }
    queue_path.write_text(json.dumps(queue_row) + "\n", encoding="utf-8")
    queue_sha256 = hashlib.sha256(queue_path.read_bytes()).hexdigest()
    (queue_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "catalog-sha",
                "snapshot_cutoff": "2026-08-04",
                "counts": {"priority_relation_review_queue": 1},
                "output_sha256": {"priority_relation_review_queue.jsonl": queue_sha256},
            }
        ),
        encoding="utf-8",
    )
    decision = {
        "relation_candidate_id": "candidate-1",
        "decision_status": "REVIEWED_NO_DIRECT_SOURCE_FOUND",
        "prior_relation_review_decision": "NEEDS_SOURCE_SPAN",
        "source_external_id": "1",
        "target_external_id": "2",
        "relation_type_raw": 9,
        "source_artifact_sha256": "source-sha",
        "target_artifact_sha256": "target-sha",
        "checked_source_scope": "FULL_OFFICIAL_SOURCE_DOCUMENT_AND_ENDPOINT",
        "review_reason_code": "NO_DIRECT_SOURCE_SPAN_FOUND",
        "review_basis": "Đã kiểm tra toàn văn nguồn và endpoint nhưng không có span trực tiếp.",
        "official_source_url": "https://vbpl.vn/source",
        "reviewed_at": "2026-08-09T00:00:00+00:00",
    }
    root = {
        "schema_version": 3,
        "snapshot_cutoff": "2026-08-04",
        "catalog_sha256": "catalog-sha",
        "review_source_queue_sha256": queue_sha256,
        "review_source_queue_count": 1,
        "normative_graph_eligible": False,
        "decisions": [decision],
    }
    path = tmp_path / "reviews.json"
    path.write_text(json.dumps(root), encoding="utf-8")

    assert _load_relation_review_decisions(path, "catalog-sha", "2026-08-04", queue_path) == {
        "candidate-1": decision
    }

    path.write_text(json.dumps(root | {"decisions": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="batch is incomplete"):
        _load_relation_review_decisions(path, "catalog-sha", "2026-08-04", queue_path)

    path.write_text(json.dumps(root | {"review_source_queue_sha256": "stale"}), encoding="utf-8")
    with pytest.raises(ValueError, match="source queue is stale"):
        _load_relation_review_decisions(path, "catalog-sha", "2026-08-04", queue_path)

    stale_decision = decision | {"target_external_id": "3"}
    path.write_text(json.dumps(root | {"decisions": [stale_decision]}), encoding="utf-8")
    with pytest.raises(ValueError, match="stale review batch decision"):
        _load_relation_review_decisions(path, "catalog-sha", "2026-08-04", queue_path)

    endpoint_queue_row = queue_row | {"relation_review_decision": "NEEDS_ENDPOINT"}
    queue_path.write_text(json.dumps(endpoint_queue_row) + "\n", encoding="utf-8")
    queue_sha256 = hashlib.sha256(queue_path.read_bytes()).hexdigest()
    run = json.loads((queue_dir / "run.json").read_text(encoding="utf-8"))
    run["output_sha256"]["priority_relation_review_queue.jsonl"] = queue_sha256
    (queue_dir / "run.json").write_text(json.dumps(run), encoding="utf-8")
    endpoint_decision = decision | {
        "prior_relation_review_decision": "NEEDS_ENDPOINT",
        "target_artifact_sha256": None,
        "checked_source_scope": "FULL_OFFICIAL_SOURCE_DOCUMENT_ENDPOINT_UNAVAILABLE",
        "review_reason_code": "MISSING_VERIFIED_ENDPOINT",
    }
    endpoint_root = root | {
        "schema_version": 4,
        "review_source_queue_sha256": queue_sha256,
        "decisions": [endpoint_decision],
    }
    path.write_text(json.dumps(endpoint_root), encoding="utf-8")

    assert _load_relation_review_decisions(path, "catalog-sha", "2026-08-04", queue_path) == {
        "candidate-1": endpoint_decision
    }


@pytest.mark.parametrize("number", ["145/2004/NĐ-CP", "85/1998/NĐ-CP", "127/2008/NĐ-CP"])
def test_expiry_belongs_to_guiding_circular_not_decree_in_its_title(number):
    text = (
        "Thông tư số 04/2006/TT-BLĐTBXH ngày 21 tháng 6 năm 2006 "
        f"hướng dẫn thi hành một số điều của Nghị định số {number} "
        "của Chính phủ quy định về lao động hết hiệu lực thi hành "
        "kể từ ngày Thông tư này có hiệu lực thi hành."
    )
    start = text.index(number)
    assert _relation_context_kind(text, start, start + len(number))[0] == "REFERENCES"
    own = "04/2006/TT-BLĐTBXH"
    start = text.index(own)
    assert _relation_context_kind(text, start, start + len(own))[0] == "REPEALS"


def test_expiry_does_not_cross_sentence_or_accept_negative_predicate():
    for text in (
        "Nghị định số 12/2020/NĐ-CP vẫn được áp dụng. Thông tư số 1/2021/TT-BTC hết hiệu lực.",
        "Nghị định số 12/2020/NĐ-CP không hết hiệu lực thi hành.",
    ):
        number = "12/2020/NĐ-CP"
        start = text.index(number)
        assert _relation_context_kind(text, start, start + len(number))[0] == "REFERENCES"


def test_direct_expiry_document_list_preserves_both_subjects():
    text = "Nghị định số 1/2020/NĐ-CP và Nghị định số 2/2020/NĐ-CP hết hiệu lực thi hành."
    for number in ("1/2020/NĐ-CP", "2/2020/NĐ-CP"):
        start = text.index(number)
        assert _relation_context_kind(text, start, start + len(number))[0] == "REPEALS"


@pytest.mark.parametrize(
    "text",
    [
        "Các thông tư hướng dẫn Nghị định số 127/2008/NĐ-CP hết hiệu lực thi hành.",
        "Theo Nghị định số 127/2008/NĐ-CP, Thông tư này hết hiệu lực.",
        "Nghị định số 127/2008/NĐ-CP không    hết hiệu lực.",
        "Nghị định số 127/2008/NĐ-CP chưa bị hết hiệu lực.",
    ],
)
def test_first_number_does_not_replace_document_subject_or_negative_predicate(text):
    number = "127/2008/NĐ-CP"
    start = text.index(number)
    assert _relation_context_kind(text, start, start + len(number))[0] == "REFERENCES"


def test_named_law_is_direct_expiry_subject():
    text = "Luật Bảo hiểm xã hội số 58/2014/QH13 hết hiệu lực thi hành kể từ ngày Luật này có hiệu lực."
    number = "58/2014/QH13"
    start = text.index(number)
    assert _relation_context_kind(text, start, start + len(number))[0] == "REPEALS"


@pytest.mark.parametrize(
    "consumers,resolution,expected",
    [
        ([], "RESOLVED", True),
        (["B0"], "RESOLVED", True),
        (["C1"], "RESOLVED", False),
        ([], "UNKNOWN", False),
    ],
)
def test_relation_scope_proof_only_skips_verified_non_c1_workload(consumers, resolution, expected):
    from labor_law_rag.cross_document.domain_relations import _relation_processing_scope_proof

    item = {
        "action_type": "REPEAL",
        "artifact_id": "artifact",
        "artifact_locator": "source",
        "asserted_by_provision_id": "provision",
        "subject_id": "candidate",
    }
    decision = {"decision": "VERIFIED"}
    ledger = {"consumer_resolution_status": resolution, "consumers": consumers}
    evidence = {
        "context_relation_type": "REPEALS",
        "artifact_id": "artifact",
        "artifact_locator": "source",
    }
    context = {
        "by_pair": {("source", "target"): [(item, decision, ledger)]},
        "provisions": {"provision": {"parent_id": None}},
        "ledger_sha256": "ledger",
    }
    proof = _relation_processing_scope_proof("source", "target", evidence, context)
    assert (proof is not None) is expected
    context["by_pair"]["source", "target"].append(
        (
            item | {"subject_id": "pending"},
            {"decision": "NEEDS_SOURCE"},
            {"consumer_resolution_status": "UNKNOWN", "consumers": ["C1"]},
        )
    )
    assert _relation_processing_scope_proof("source", "target", evidence, context) is None
    assert (
        _relation_processing_scope_proof(
            "source", "target", evidence | {"artifact_locator": "other"}, context
        )
        is None
    )


def test_relation_identity_cannot_reuse_same_number_from_another_year():
    from labor_law_rag.cross_document.action_targets import (
        _DOCUMENT_NUMBER,
        _reference_identity_date_matches,
    )

    text = "Thay thế Nghị định số 58/CP ngày 03 tháng 10 năm 1996 về cấp giấy phép lao động."
    match = _DOCUMENT_NUMBER.search(text)
    assert match is not None
    target = {
        "number_normalized": "58/CP",
        "issue_date": "1997-05-31",
        "title": "Nghị định số 58/CP Về việc trả lương cho người lao động tham gia đình công",
    }
    assert not _reference_identity_date_matches(text, match.start(), match.end(), target)
    assert _reference_identity_date_matches(
        text, match.start(), match.end(), target | {"issue_date": None}
    )
    assert _reference_identity_date_matches(
        text, match.start(), match.end(), target | {"issue_date": "1996-10-03"}
    )
