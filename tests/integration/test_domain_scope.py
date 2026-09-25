import inspect
import json

import pytest

import labor_law_rag.cross_document.domain_scope as domain_scope_module
from labor_law_rag.cross_document.domain_scope import (
    DOMAIN_SCOPE_VALUES,
    _action_target_domain,
    _endpoint_document_id,
    _official_metadata_domain,
    _official_metadata_labor_scope,
    _official_metadata_out_of_scope,
    _provision_content_terms,
    _provision_domain_decision,
    _source_backed_closure,
    _stage_check,
    _verified_boundary_gate,
    _verified_boundary_rows,
    build_domain_scope,
    classify_provision,
)


def test_domain_scope_accepts_review_resolution_path():
    assert "review_resolution_path" in inspect.signature(build_domain_scope).parameters


def test_domain_scope_inherits_verified_ancestor_for_unclassified_child():
    provisions = {
        "article": {"provision_id": "article", "parent_id": None},
        "clause": {"provision_id": "clause", "parent_id": "article"},
    }
    decisions = {"article": "HDLD_LIFECYCLE"}
    helper = getattr(domain_scope_module, "_inherit_ancestor_domain", None)
    assert callable(helper)
    assert helper("clause", provisions, decisions) == "HDLD_LIFECYCLE"
    assert helper("clause", provisions, decisions, allow_ancestor_context=False) is None


def test_domain_scope_rejects_unrelated_health_care_child():
    helper = getattr(domain_scope_module, "_ancestor_child_compatible", None)
    assert callable(helper)
    assert not helper("Hợp đồng khám bệnh, chữa bệnh bảo hiểm y tế", "BHTN_TERMINATION")


def test_document_registry_prior_requires_one_strong_local_domain_signal():
    helper = getattr(domain_scope_module, "_registry_local_domain", None)
    assert callable(helper)
    assert helper("Điều kiện giao kết hợp đồng lao động", ["HDLD_LIFECYCLE"]) == ("HDLD_LIFECYCLE")
    assert (
        helper(
            "Nhà ở và công trình dịch vụ cho người lao động trong khu công nghiệp",
            ["HDLD_LIFECYCLE"],
        )
        is None
    )
    assert helper("Hồ sơ và điều kiện hưởng trợ cấp thất nghiệp", ["BHTN_TERMINATION"]) == (
        "BHTN_TERMINATION"
    )
    assert (
        helper(
            "Người lao động tham gia và đóng bảo hiểm xã hội, đồng thời lập hồ sơ hưởng bảo hiểm thất nghiệp",
            ["BHTN_TERMINATION", "BHXH_HDLD"],
        )
        is None
    )


def test_title_cannot_override_provision_content():
    title = "Xử phạt lao động, bảo hiểm xã hội, đi làm việc ở nước ngoài"
    assert classify_provision("Buộc giao kết hợp đồng lao động bằng văn bản", title) == (
        "HDLD_LIFECYCLE"
    )
    assert classify_provision("Điều khoản thi hành", "Hợp đồng lao động") == "UNKNOWN"


def test_official_metadata_negative_scope_requires_no_local_labor_signal():
    assert _official_metadata_out_of_scope(
        "Luật Doanh nghiệp số 59/2020/QH14", "Điều khoản về vốn và cổ phần."
    )
    assert not _official_metadata_out_of_scope(
        "Luật Doanh nghiệp số 59/2020/QH14",
        "Người sử dụng lao động giao kết hợp đồng lao động.",
    )


def test_official_metadata_scope_accepts_core_labor_documents():
    assert _official_metadata_labor_scope(
        "Nghị định số 145/2020/NĐ-CP Quy định chi tiết và hướng dẫn thi hành một số điều "
        "của Bộ luật Lao động về điều kiện lao động và quan hệ lao động"
    )
    assert _official_metadata_labor_scope("Bộ Luật lao động số 45/2019/QH14")
    assert not _official_metadata_labor_scope("Luật Tố tụng hành chính số 93/2015/QH13")


def test_official_metadata_domain_accepts_single_labor_cluster_only():
    assert _official_metadata_domain("Luật Bảo hiểm xã hội số 58/2014/QH13") == "BHXH_HDLD"
    assert _official_metadata_domain("Luật Việc làm số 38/2013/QH13") == "BHTN_TERMINATION"
    assert _official_metadata_domain("Bộ luật Lao động số 45/2019/QH14") == "HDLD_LIFECYCLE"
    assert _official_metadata_domain("Nghị định về bảo hiểm xã hội và bảo hiểm thất nghiệp") is None
    assert (
        _official_metadata_domain("Nghị định quy định cơ chế tài chính về bảo hiểm xã hội") is None
    )
    assert (
        _official_metadata_domain("Thông tư hướng dẫn Luật Bảo hiểm xã hội về lĩnh vực y tế")
        is None
    )


def test_metadata_negative_scope_preserves_labor_issuer_context():
    assert not _official_metadata_out_of_scope(
        "Thông tư số 11/2005/TTLT/BNV-BLĐTBXH-BTC-UBDT Hướng dẫn phụ cấp khu vực",
        "Điều khoản về mức hưởng.",
        "Bộ Lao động - Thương binh và Xã hội",
    )


def test_official_metadata_marks_constitution_out_of_scope():
    assert _official_metadata_out_of_scope("Hiến pháp năm 2013", "Điều khoản về tổ chức nhà nước.")


def test_context_does_not_mix_investment_or_other_insurance():
    assert (
        classify_provision(
            "Hồ sơ gửi tiền tại ngân hàng thương mại",
            "Hoạt động đầu tư từ quỹ bảo hiểm xã hội, bảo hiểm y tế, bảo hiểm thất nghiệp",
        )
        == "UNKNOWN"
    )
    assert (
        classify_provision(
            "Người sử dụng lao động đóng bảo hiểm thất nghiệp hằng tháng",
            "Luật Bảo hiểm xã hội",
        )
        == "UNKNOWN"
    )


def test_context_requires_local_business_signal():
    assert classify_provision("Thời hạn thực hiện hợp đồng", "Hợp đồng lao động") == (
        "HDLD_LIFECYCLE"
    )
    assert classify_provision("Hồ sơ và điều kiện hưởng", "Bảo hiểm thất nghiệp") == (
        "BHTN_TERMINATION"
    )
    assert classify_provision("Người sử dụng lao động phải đóng hằng tháng", "Bảo hiểm xã hội") == (
        "BHXH_HDLD"
    )
    assert classify_provision("Giao kết hợp đồng mua bán trái phiếu", "Hợp đồng lao động") == (
        "UNKNOWN"
    )
    assert (
        classify_provision(
            "Hồ sơ và điều kiện hưởng", "Bảo hiểm thất nghiệp", verification_status="CONFLICT"
        )
        == "UNKNOWN"
    )


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Giao kết hợp đồng mua bán trái phiếu", "UNKNOWN"),
        (
            "Điều kiện hưởng lương hưu của người lao động có thời gian đóng bảo hiểm xã hội",
            "OUT_OF_SCOPE",
        ),
    ],
)
def test_unrelated_contracts_and_pensions_are_not_labor_scope(text, expected):
    assert classify_provision(text) == expected


def test_action_scope_uses_successor_then_repealed_version():
    versions = {
        "old": {"text_normalized": "Giao kết hợp đồng lao động"},
        "new": {"text_normalized": "Điều kiện hưởng lương hưu"},
    }
    action = {"asserted_by_provision_id": "unrelated-source", "ends_version_id": "old"}
    assert _action_target_domain(action, versions) == "HDLD_LIFECYCLE"
    assert _action_target_domain(action | {"creates_version_id": "new"}, versions) == (
        "OUT_OF_SCOPE"
    )
    assert _action_target_domain(action | {"creates_version_id": "missing"}, versions) == (
        "UNKNOWN"
    )


def test_stage_rejects_changed_output(tmp_path):
    import hashlib

    output = tmp_path / "documents.jsonl"
    output.write_text("original", encoding="utf-8")
    (tmp_path / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "c",
                "scope_config_sha256": "a" * 64,
                "output_sha256": {
                    "documents.jsonl": hashlib.sha256(output.read_bytes()).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    _stage_check(tmp_path, "c", "a" * 64)
    output.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum mismatch"):
        _stage_check(tmp_path, "c", "a" * 64)


def test_domain_enum_is_exactly_the_three_current_clusters_and_gates():
    assert DOMAIN_SCOPE_VALUES == frozenset(
        {"HDLD_LIFECYCLE", "BHTN_TERMINATION", "BHXH_HDLD", "BOUNDARY", "OUT_OF_SCOPE", "UNKNOWN"}
    )


def test_provision_classifier_accepts_the_three_domain_clusters():
    assert (
        classify_provision("Điều kiện giao kết và chấm dứt hợp đồng lao động") == "HDLD_LIFECYCLE"
    )
    assert (
        classify_provision("Điều kiện hưởng trợ cấp thất nghiệp khi chấm dứt hợp đồng")
        == "BHTN_TERMINATION"
    )
    assert (
        classify_provision(
            "Người lao động có trách nhiệm đóng bảo hiểm xã hội theo hợp đồng lao động"
        )
        == "BHXH_HDLD"
    )
    assert classify_provision("Đối tượng tham gia và đóng bảo hiểm xã hội") == "UNKNOWN"
    assert (
        classify_provision("Đối thoại và thương lượng tập thể; tổ chức đình công")
        == "HDLD_LIFECYCLE"
    )
    assert (
        classify_provision("Hồ sơ hưởng BHTN nộp tại trung tâm dịch vụ việc làm")
        == "BHTN_TERMINATION"
    )


def test_provision_classifier_rejects_independent_domains_and_conflicts():
    assert classify_provision("Điều kiện hưởng lương hưu và chế độ tử tuất") == "OUT_OF_SCOPE"
    assert classify_provision("Chính sách tạo việc làm và dịch vụ việc làm") == "OUT_OF_SCOPE"
    assert classify_provision("Quy định chung về bảo hiểm thất nghiệp") == "UNKNOWN"
    assert classify_provision("Chế độ bảo hiểm xã hội") == "UNKNOWN"
    assert classify_provision("Hợp đồng lao động", verification_status="CONFLICT") == "UNKNOWN"


@pytest.mark.parametrize("fund,rate", [("ốm đau và thai sản", "3"), ("hưu trí và tử tuất", "22")])
def test_wage_contribution_rates_are_not_excluded_by_fund_names(fund, rate):
    # Điều 32 khoản 1 Luật 41/2024/QH15: tỷ lệ đóng, không phải điều kiện hưởng chế độ.
    text = f"{rate}% tiền lương làm căn cứ đóng bảo hiểm xã hội vào quỹ {fund}"
    assert classify_provision(text, "Luật Bảo hiểm xã hội") == "BHXH_HDLD"
    assert classify_provision(text.replace(" ", "\n")) == "BHXH_HDLD"
    assert "bảo hiểm xã hội" in _provision_content_terms(text)
    assert _provision_domain_decision(text, document_title="Luật Bảo hiểm xã hội") == (
        "BHXH_HDLD",
        True,
    )
    for status in ("UNKNOWN", "CONFLICT"):
        assert classify_provision(text, verification_status=status) == "UNKNOWN"
        assert classify_provision(text, relation_status=status) == "UNKNOWN"


@pytest.mark.parametrize(
    "text",
    [
        "22% thu nhập làm căn cứ đóng bảo hiểm xã hội vào quỹ hưu trí và tử tuất",
        "Trợ cấp thai sản bằng 100% mức bình quân tiền lương làm căn cứ đóng bảo hiểm xã hội",
        "Người lao động đã đóng bảo hiểm xã hội đủ sáu tháng được hưởng chế độ thai sản",
    ],
)
def test_contribution_signal_does_not_admit_voluntary_insurance_or_benefit_conditions(text):
    assert classify_provision(text, "Luật Bảo hiểm xã hội") == "OUT_OF_SCOPE"
    assert _provision_content_terms(text, "Luật Bảo hiểm xã hội") == []


def test_contribution_title_alone_does_not_override_an_independent_benefit():
    title = "3% tiền lương làm căn cứ đóng bảo hiểm xã hội vào quỹ ốm đau và thai sản"
    assert classify_provision("Điều kiện hưởng chế độ thai sản", title) == "OUT_OF_SCOPE"


def test_boundary_requires_verified_one_hop_source_span_and_endpoint():
    relation = {
        "verification_status": "VERIFIED",
        "required_for_domain": True,
        "domain_clusters": ["BOUNDARY"],
        "source_document_key": "45/2019/QH14",
        "target_document_key": "145/2020/NĐ-CP",
        "source_span": {"artifact_id": "a", "locator": "$.data", "text": "Dẫn chiếu"},
    }
    assert _verified_boundary_gate(relation)
    relation["verification_status"] = "CANDIDATE"
    assert not _verified_boundary_gate(relation)


def test_boundary_rejects_unresolved_endpoint_or_missing_source_span():
    relation = {
        "verification_status": "VERIFIED",
        "required_for_domain": True,
        "domain_clusters": ["BOUNDARY"],
        "source_document_key": "45/2019/QH14",
        "target_document_key": "145/2020/NĐ-CP",
        "source_span": {"artifact_id": "a", "locator": "$.data", "text": "Dẫn chiếu"},
    }
    relation["target_document_key"] = ""
    assert not _verified_boundary_gate(relation)
    relation["target_document_key"] = "145/2020/NĐ-CP"
    relation["source_span"]["text"] = ""
    assert not _verified_boundary_gate(relation)


def test_action_ids_cannot_open_boundary_without_verified_relation_object():
    assert _provision_domain_decision(False, ["action-1"], [])[0] == "UNKNOWN"
    relation = {
        "verification_status": "VERIFIED",
        "required_for_domain": True,
        "source_document_id": "source",
        "target_document_id": "target",
        "source_span": {"artifact_id": "a", "locator": "$.x", "text": "dẫn chiếu"},
    }
    assert _provision_domain_decision(False, [relation], [])[0] == "BOUNDARY"


def test_key_only_endpoint_must_resolve_to_stable_id():
    row = {"source_document_key": "missing"}
    assert _endpoint_document_id(row, "source", {}) is None
    assert (
        _endpoint_document_id(
            row,
            "source",
            {},
            {"artifacts": [{"document_key": "missing", "source_id": "90320"}]},
        )
        == "90320"
    )


def test_verified_boundary_rows_resolve_catalog_endpoints_and_reject_candidates(tmp_path):
    relation_path = tmp_path / "relations.jsonl"
    rows = [
        {
            "relation_id": "candidate",
            "verification_status": "CANDIDATE",
            "required_for_domain": True,
            "domain_clusters": ["BOUNDARY"],
            "source_document_key": "45/2019/QH14",
            "target_document_key": "145/2020/NĐ-CP",
            "source_span": {"artifact_id": "a", "locator": "$.x", "text": "dẫn chiếu"},
        },
        {
            "relation_id": "verified",
            "verification_status": "VERIFIED",
            "required_for_domain": True,
            "domain_clusters": ["BOUNDARY"],
            "source_document_key": "45/2019/QH14",
            "target_document_key": "145/2020/NĐ-CP",
            "source_span": {"artifact_id": "a", "locator": "$.x", "text": "dẫn chiếu"},
        },
    ]
    relation_path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    result = _verified_boundary_rows(
        [tmp_path],
        {
            "artifacts": [
                {"source_id": "1", "document_key": "45/2019/QH14"},
                {"source_id": "2", "document_key": "145/2020/NĐ-CP"},
            ]
        },
        {},
    )
    assert [row["relation_id"] for row in result] == ["verified"]


def test_stage_requires_a_valid_scope_hash(tmp_path):
    (tmp_path / "run.json").write_text(
        json.dumps(
            {"status": "SUCCEEDED", "catalog_sha256": "c", "scope_config_sha256": "missing"}
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="scope_config_sha256"):
        _stage_check(tmp_path, "c", "a" * 64)


def test_source_backed_closure_does_not_recurse_beyond_one_hop():
    documents, actions = _source_backed_closure(
        {"seed": {"basis": "CURATED_REQUIRED_SEED"}},
        [
            {
                "action_id": "first",
                "source_document_id": "child",
                "target_document_id": "seed",
                "domain_clusters": ["BOUNDARY"],
                "verification_status": "VERIFIED",
                "required_for_domain": True,
                "source_document_key": "child",
                "target_document_key": "seed",
                "source_span": {"artifact_id": "a", "locator": "$.x", "text": "dẫn chiếu"},
            },
            {
                "action_id": "second",
                "source_document_id": "grandchild",
                "target_document_id": "child",
                "domain_clusters": ["BOUNDARY"],
                "verification_status": "VERIFIED",
                "required_for_domain": True,
                "source_document_key": "grandchild",
                "target_document_key": "child",
                "source_span": {"artifact_id": "a", "locator": "$.x", "text": "dẫn chiếu"},
            },
        ],
    )
    assert set(documents) == {"seed", "child"}
    assert actions == {"first"}
