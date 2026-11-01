"""Hồi quy ngữ cảnh domain bằng các Điều có nguồn thật trong snapshot expand."""

import json
from pathlib import Path

import pytest

from labor_law_rag.cross_document.domain_scope import (
    _action_target_domain,
    _classify_source_domain,
    build_domain_scope,
    build_provision_domain_scope,
)
from tests.integration.test_adjudication import _write_jsonl
from tests.integration.test_provision_domain_scope import _fresh_sources, _json, _rows, _save


def _source_scope(tmp_path, *, blocked=False):
    fixture = json.loads(
        (Path(__file__).parents[1] / "fixtures/domain_source_context.json").read_text()
    )
    sources = _fresh_sources(tmp_path)
    nodes = fixture["nodes"]
    if blocked:
        for node in nodes:
            if "ARTICLE:18" in node["structure_path"] and node["node_type"] == "POINT":
                node["structure_issues"] = ["AMBIGUOUS_SOURCE_STRUCTURE"]
    identity_hash = _write_jsonl(sources[2] / "documents.jsonl", fixture["documents"])
    structure_hash = _write_jsonl(sources[3] / "structure_candidates.jsonl", nodes)
    for directory, name, checksum in (
        (sources[2], "documents.jsonl", identity_hash),
        (sources[3], "structure_candidates.jsonl", structure_hash),
    ):
        run = _json(directory / "run.json")
        run["output_sha256"][name] = checksum
        if directory == sources[3]:
            run["input_identity_documents_sha256"] = identity_hash
        _save(directory / "run.json", run)
    output = tmp_path / "domain"
    build_provision_domain_scope(*sources[:5], output)
    return _rows(output / "provision_domain_decisions.jsonl"), fixture


@pytest.mark.parametrize("article", ["15", "18", "21", "61"])
def test_contract_article_uses_heading_and_chapeau_without_repeated_keywords(tmp_path, article):
    rows, fixture = _source_scope(tmp_path)
    contract_ids = {
        d["document_id"] for d in fixture["documents"] if d["number_normalized"] == "45/2019/QH14"
    }
    selected = [
        r
        for r in rows
        if r["document_id"] in contract_ids and f"ARTICLE:{article}" in r["path_raw"]
    ]
    assert selected
    assert {r["domain_decision"] for r in selected} == {"HDLD_LIFECYCLE"}
    assert all(r["labor_domain_eligible"] for r in selected)


def test_pension_conditions_remain_outside_even_when_a_point_mentions_contributions(tmp_path):
    rows, _ = _source_scope(tmp_path)
    selected = [r for r in rows if "ARTICLE:54" in r["path_raw"]]
    assert selected
    assert {r["domain_decision"] for r in selected} == {"OUT_OF_SCOPE"}
    assert not any(r["labor_domain_eligible"] for r in selected)


def test_context_does_not_hide_real_structure_blockers(tmp_path):
    rows, _ = _source_scope(tmp_path, blocked=True)
    selected = [r for r in rows if "ARTICLE:18" in r["path_raw"] and r["node_type"] == "POINT"]
    assert {r["domain_decision"] for r in selected} == {"UNKNOWN"}
    assert {r["domain_decision_reason"] for r in selected} == {"SOURCE_STRUCTURE_ISSUES"}


def test_decisions_bind_the_actual_heading_and_ancestor_used(tmp_path):
    rows, _ = _source_scope(tmp_path)
    article = next(r for r in rows if r["path_raw"][-1] == "ARTICLE:15")
    point = next(r for r in rows if r["path_raw"][-3:] == ["ARTICLE:18", "CLAUSE:3", "POINT:a"])
    assert article["domain_decision_basis"] == "SOURCE_HEADING"
    assert article["heading_text"] == "Điều 15. Nguyên tắc giao kết hợp đồng lao động"
    assert point["domain_context_source_provision_id"] == point["parent_id"]
    assert "Người giao kết hợp đồng lao động" in point["domain_context"]


@pytest.mark.parametrize(
    "title,text,expected",
    [
        ("Bộ luật Lao động số 45/2019/QH14", "Điều khoản thi hành", "HDLD_LIFECYCLE"),
        ("Luật Bảo hiểm xã hội", "Đóng hằng tháng", "BHXH_HDLD"),
        ("Nghị định về bảo hiểm xã hội và bảo hiểm thất nghiệp", "Quy định chung", "UNKNOWN"),
        ("Luật Bảo hiểm xã hội", "Cán bộ, công chức, viên chức;", "OUT_OF_SCOPE"),
        ("Luật Bảo hiểm xã hội", "Đối tượng tham gia bảo hiểm xã hội tự nguyện", "OUT_OF_SCOPE"),
        ("Nghị định quy định chính sách điều chỉnh lương hưu", "Quy định chung", "OUT_OF_SCOPE"),
        ("Quy định về hợp đồng lao động", "Giao kết hợp đồng mua bán trái phiếu", "OUT_OF_SCOPE"),
        ("Quy định về cho thuê lại lao động", "Hợp đồng thuê lại lao động", "HDLD_LIFECYCLE"),
    ],
)
def test_metadata_completes_context_without_overriding_an_independent_topic(title, text, expected):
    row = _classify_source_domain(text, document_title=title, node_type="CLAUSE")
    assert row["domain_decision"] == expected
    assert row["labor_domain_eligible"] == (expected not in {"UNKNOWN", "OUT_OF_SCOPE"})


def test_unknown_source_ancestor_does_not_become_a_metadata_based_context():
    parent = {
        "heading_text": "Điều 18. Thẩm quyền giao kết hợp đồng lao động",
        "domain_decision": "UNKNOWN",
        "domain_decision_reason": "SOURCE_STRUCTURE_ISSUES",
        "node_type": "ARTICLE",
    }
    row = _classify_source_domain(
        "Người được ủy quyền;",
        node_type="POINT",
        ancestors=[parent],
        document_title="Bộ luật Lao động số 45/2019/QH14",
    )
    assert row["domain_decision"] == "UNKNOWN"
    assert row["domain_decision_reason"] == "SOURCE_ANCESTOR_CONTEXT_UNRESOLVED"


def test_verified_action_endpoints_use_the_same_chapeau_context():
    text = "Người đại diện theo pháp luật của doanh nghiệp hoặc người được ủy quyền;"
    versions = {
        "v": {"provision_id": "p", "text_normalized": text, "verification_status": "VERIFIED"}
    }
    context = {"p": "Người giao kết hợp đồng lao động bên phía người sử dụng lao động là:"}
    assert _action_target_domain({"creates_version_id": "v"}, versions, context) == "HDLD_LIFECYCLE"
    versions["v"]["text_normalized"] = "Người lao động có đủ 20 năm đóng bảo hiểm xã hội;"
    context["p"] = "Điều kiện hưởng lương hưu"
    assert _action_target_domain({"creates_version_id": "v"}, versions, context) == "OUT_OF_SCOPE"


def test_mixed_employment_subjects_report_the_missing_scope_instead_of_a_regex_miss():
    row = _classify_source_domain(
        "Đối tượng :",
        document_title="Thông tư số 9/LĐTBXH-TT Hướng dẫn bổ sung đối tượng hưởng phụ cấp thâm niên "
        "giáo viên và cán bộ giảng dạy về nghỉ theo chế độ bảo hiểm xã hội",
    )
    assert row["domain_decision"] == "UNKNOWN"
    assert row["domain_decision_reason"] == "MIXED_DOCUMENT_REQUIRES_LOCAL_SCOPE"


@pytest.mark.parametrize(
    "title,expected",
    [
        (
            "Quy định chức năng, nhiệm vụ, quyền hạn và cơ cấu tổ chức của Bộ Lao động",
            "OUT_OF_SCOPE",
        ),
        ("Hướng dẫn thực hiện chế độ phụ cấp khu vực", "OUT_OF_SCOPE"),
        ("Quy định tuyển dụng và quản lý người nước ngoài làm việc tại Việt Nam", "HDLD_LIFECYCLE"),
        ("Quy chế lao động đối với các xí nghiệp có vốn đầu tư nước ngoài", "HDLD_LIFECYCLE"),
        ("Hướng dẫn chuyển xếp lương trong các công ty nhà nước", "HDLD_LIFECYCLE"),
        ("Tổ chức và hoạt động của Hội đồng trọng tài lao động", "HDLD_LIFECYCLE"),
        (
            "Quy định người lao động và chuyên gia Việt Nam đi làm việc có thời hạn ở nước ngoài",
            "OUT_OF_SCOPE",
        ),
    ],
)
def test_official_topics_complete_generic_nodes_in_expanded_snapshot(title, expected):
    row = _classify_source_domain("Phạm vi áp dụng", document_title=title, node_type="ARTICLE")
    assert row["domain_decision"] == expected
    assert row["domain_context"] == title


@pytest.mark.parametrize(
    "topic", ["LĨNH VỰC GIÁO DỤC NGHỀ NGHIỆP", "LĨNH VỰC PHÒNG, CHỐNG TỆ NẠN XÃ HỘI"]
)
def test_chapter_direct_chapeau_resolves_children_without_repeated_topic(topic):
    parent = _classify_source_domain(
        topic,
        heading_text="Chương II",
        node_type="CHAPTER",
        ancestors=[
            {
                "provision_id": "root",
                "node_type": "PART",
                "heading_text": "Bộ luật Lao động",
                "domain_decision": "HDLD_LIFECYCLE",
            }
        ],
    )
    assert parent["domain_decision"] == "OUT_OF_SCOPE"
    assert topic in parent["domain_context"]
    assert parent["domain_context_source_provision_id"] is None
    child = _classify_source_domain(
        "Điều kiện cấp giấy phép",
        node_type="CLAUSE",
        ancestors=[
            parent
            | {
                "heading_text": "Chương II",
                "direct_content": topic,
                "node_type": "CHAPTER",
                "provision_id": "chapter",
            }
        ],
    )
    assert child["domain_decision"] == "OUT_OF_SCOPE"
    assert child["domain_context_source_provision_id"] == "chapter"


def test_administrative_metadata_does_not_hide_an_explicit_labor_contract():
    row = _classify_source_domain(
        "Người lao động giao kết hợp đồng lao động.",
        document_title="Quy định chức năng, nhiệm vụ, quyền hạn và cơ cấu tổ chức của Bộ Lao động",
        node_type="CLAUSE",
    )
    assert row["domain_decision"] == "HDLD_LIFECYCLE"
    assert row["domain_decision_basis"] == "DIRECT_SOURCE_CONTENT"


@pytest.mark.parametrize(
    "heading,expected",
    [
        ("Điều 59. Thẩm quyền xử phạt của cơ quan Bảo hiểm xã hội", "OUT_OF_SCOPE"),
        ("Điều 5. Thời hiệu xử phạt vi phạm hành chính", "OUT_OF_SCOPE"),
        (
            "Điều 39. Vi phạm quy định về đóng bảo hiểm xã hội bắt buộc, bảo hiểm thất nghiệp",
            "BHXH_HDLD",
        ),
    ],
)
def test_mixed_penalty_decree_uses_local_heading_and_child_context(heading, expected):
    title = (
        "Xử phạt vi phạm hành chính trong lĩnh vực lao động, bảo hiểm xã hội, "
        "người lao động Việt Nam đi làm việc ở nước ngoài theo hợp đồng"
    )
    parent = _classify_source_domain(
        "", heading_text=heading, node_type="ARTICLE", document_title=title
    )
    assert parent["domain_decision"] == expected
    child = _classify_source_domain(
        "Phạt tiền từ 1.000.000 đồng đến 3.000.000 đồng đối với người sử dụng lao động "
        "có một trong các hành vi sau đây:",
        node_type="CLAUSE",
        document_title=title,
        ancestors=[parent | {"heading_text": heading, "node_type": "ARTICLE"}],
    )
    assert child["domain_decision"] == expected


@pytest.mark.parametrize(
    "title,heading,text",
    [
        ("Quy định chính sách hỗ trợ tạo việc làm", "Chương II", "CHÍNH SÁCH VIỆC LÀM CÔNG"),
        ("Quy định về giám định y khoa", "Chương III", "KHÁM GIÁM ĐỊNH ĐỂ HƯỞNG BẢO HIỂM XÃ HỘI"),
        (
            "Thông tư về quy trình kiểm tra lĩnh vực bảo hiểm y tế",
            "Điều 22. Kiểm tra đột xuất",
            "Bảo hiểm xã hội Việt Nam thực hiện kiểm tra đột xuất.",
        ),
    ],
)
def test_local_topic_does_not_treat_agency_or_public_employment_as_core(title, heading, text):
    row = _classify_source_domain(
        text, heading_text=heading, node_type="ARTICLE", document_title=title
    )
    assert row["domain_decision"] == "OUT_OF_SCOPE"


def test_mixed_mandatory_and_voluntary_insurance_does_not_exclude_mandatory_child():
    parent = _classify_source_domain(
        "tự nguyện",
        heading_text="Điều 2. Đối tượng tham gia bảo hiểm xã hội bắt buộc và bảo hiểm xã hội",
        node_type="ARTICLE",
        document_title="Luật Bảo hiểm xã hội",
    )
    assert parent["domain_decision"] == "UNKNOWN"
    child = _classify_source_domain(
        "Người lao động tham gia bảo hiểm xã hội bắt buộc theo hợp đồng lao động.",
        node_type="CLAUSE",
        document_title="Luật Bảo hiểm xã hội",
        ancestors=[
            parent
            | {
                "node_type": "ARTICLE",
                "heading_text": "Đối tượng tham gia bảo hiểm xã hội bắt buộc và tự nguyện",
            }
        ],
    )
    assert child["domain_decision"] == "BHXH_HDLD"


def test_expanded_snapshot_regressions_use_real_source_and_parent_context(tmp_path):
    fixture = json.loads(
        (Path(__file__).parents[1] / "fixtures/domain_expanded_source_context.json").read_text()
    )
    sources = _fresh_sources(tmp_path)
    identity_hash = _write_jsonl(sources[2] / "documents.jsonl", fixture["documents"])
    structure_hash = _write_jsonl(sources[3] / "structure_candidates.jsonl", fixture["nodes"])
    for directory, name, checksum in (
        (sources[2], "documents.jsonl", identity_hash),
        (sources[3], "structure_candidates.jsonl", structure_hash),
    ):
        run = _json(directory / "run.json")
        run["output_sha256"][name] = checksum
        if directory == sources[3]:
            run["input_identity_documents_sha256"] = identity_hash
        _save(directory / "run.json", run)
    output = tmp_path / "expanded"
    build_provision_domain_scope(*sources[:5], output)
    actual = {
        r["source_node_candidate_id"]: r for r in _rows(output / "provision_domain_decisions.jsonl")
    }
    for check in fixture["checks"]:
        row = actual[check["source_node_candidate_id"]]
        assert row["domain_decision"] == check["expected_domain"], row


def test_legacy_final_scope_uses_heading_and_chapeau_for_source_versions(tmp_path):
    from tests.integration.test_domain_routing_regressions import _final_fixture
    from tests.integration.test_provision_domain_scope import _sha

    sources, queue, reconstruction, promotion, core = _final_fixture(tmp_path, target="core")
    run = _json(queue / "run.json")
    run.pop("provision_scope_dir")
    run["inputs"].pop("provision_scope_run_sha256")
    _save(queue / "run.json", run)
    provisions = _rows(reconstruction / "provision_identities.jsonl")
    for row in provisions:
        if row["provision_id"] == core:
            row["heading_text"] = "Điều 18. Thẩm quyền giao kết hợp đồng lao động"
    _write_jsonl(reconstruction / "provision_identities.jsonl", provisions)
    versions = _rows(reconstruction / "provision_versions.jsonl")
    for row in versions:
        if row["provision_id"] == core:
            row["text_normalized"] = "Người được ủy quyền;"
    sibling = next(r for r in provisions if r["node_type"] == "CLAUSE")
    versions.append(
        versions[0]
        | {
            "version_id": "sibling-source",
            "provision_id": sibling["provision_id"],
            "text_normalized": "Điều kiện hưởng lương hưu",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
        }
    )
    _write_jsonl(reconstruction / "provision_versions.jsonl", versions)
    run = _json(reconstruction / "run.json")
    for name in ("provision_identities.jsonl", "provision_versions.jsonl"):
        run["output_sha256"][name] = _sha(reconstruction / name)
    _save(reconstruction / "run.json", run)
    promotion_run = _json(promotion / "run.json")
    for name in ("provision_identities.jsonl", "provision_versions.jsonl"):
        promotion_run["inputs"][f"reconstruction_{name}"] = _sha(reconstruction / name)
    _save(promotion / "run.json", promotion_run)
    output = tmp_path / "final"
    build_domain_scope(sources[0], sources[1], sources[2], queue, reconstruction, promotion, output)
    rows = _rows(output / "provision_domain_decisions.jsonl")
    assert next(r for r in rows if r["provision_id"] == core)["domain_decision"] == "HDLD_LIFECYCLE"
    assert next(r for r in rows if r["node_type"] == "CLAUSE")["domain_decision"] == "OUT_OF_SCOPE"


@pytest.mark.parametrize(
    "number,expected",
    [
        ("74/2014/QH13", "OUT_OF_SCOPE"),
        ("124/2025/QH15", "OUT_OF_SCOPE"),
        ("15/2011/TT-BLĐTBXH", "OUT_OF_SCOPE"),
        ("38/2015/TT-BLĐTBXH", "OUT_OF_SCOPE"),
        ("23/2022/TT-BLĐTBXH", "OUT_OF_SCOPE"),
        ("127/2008/NĐ-CP", "BHTN_TERMINATION"),
        ("274/2025/NĐ-CP", "BHXH_HDLD"),
        ("05/2015/NĐ-CP", "HDLD_LIFECYCLE"),
    ],
)
def test_official_subject_resolves_generic_provisions_in_actual_documents(
    tmp_path, number, expected
):
    rows, fixture = _source_scope(tmp_path)
    doc_id = next(
        d["document_id"] for d in fixture["documents"] if d["number_normalized"] == number
    )
    selected = [r for r in rows if r["document_id"] == doc_id]
    assert selected
    assert {r["domain_decision"] for r in selected} == {expected}
