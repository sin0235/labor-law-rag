from labor_law_rag.cross_document.domain_scope import (
    DOMAIN_SCOPE_VALUES,
    _source_backed_closure,
    _verified_boundary_gate,
    classify_provision,
)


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


def test_provision_classifier_rejects_independent_domains_and_conflicts():
    assert classify_provision("Điều kiện hưởng lương hưu và chế độ tử tuất") == "OUT_OF_SCOPE"
    assert classify_provision("Chính sách tạo việc làm và dịch vụ việc làm") == "OUT_OF_SCOPE"
    assert classify_provision("Quy định chung về bảo hiểm thất nghiệp") == "UNKNOWN"
    assert classify_provision("Chế độ bảo hiểm xã hội") == "UNKNOWN"
    assert classify_provision("Hợp đồng lao động", verification_status="CONFLICT") == "UNKNOWN"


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


def test_source_backed_closure_does_not_recurse_beyond_one_hop():
    documents, actions = _source_backed_closure(
        {"seed": {"basis": "CURATED_REQUIRED_SEED"}},
        [
            {"action_id": "first", "source_document_id": "child", "target_document_id": "seed"},
            {
                "action_id": "second",
                "source_document_id": "grandchild",
                "target_document_id": "child",
            },
        ],
    )
    assert set(documents) == {"seed", "child"}
    assert actions == {"first"}
