from labor_law_rag.cross_document.domain_scope import (
    _provision_content_terms,
    _provision_domain_decision,
    _requires_provision_scope,
    _source_backed_closure,
    _strong_title_terms,
    _structural_context_source,
    _transition_domain_decision,
)


def test_domain_closure_uses_official_evidence_without_omnibus_leakage():
    assert _strong_title_terms("Nghị định về hợp đồng lao động và bảo hiểm xã hội") == [
        "bảo hiểm xã hội",
        "hợp đồng lao động",
    ]
    assert _strong_title_terms("Nghị định về an toàn thực phẩm") == []
    assert _strong_title_terms("Giải quyết tranh chấp lao động và thương lượng tập thể") == [
        "thương lượng tập thể",
        "tranh chấp lao động",
    ]
    assert (
        _strong_title_terms(
            "Thông tư thuộc phạm vi quản lý của Bộ Lao động - Thương binh và Xã hội"
        )
        == []
    )
    assert _strong_title_terms("Thông tư hướng dẫn vị trí việc làm của công chức") == []
    assert _requires_provision_scope("Luật Giáo dục nghề nghiệp") is True

    documents, actions = _source_backed_closure(
        {"seed": {"basis": "CURATED_REQUIRED_SEED"}},
        [
            {"action_id": "seed-out", "source_document_id": "seed", "target_document_id": "b"},
            {"action_id": "amends-seed", "source_document_id": "d", "target_document_id": "seed"},
            {"action_id": "amends-d", "source_document_id": "e", "target_document_id": "d"},
        ],
    )

    assert set(documents) == {"seed", "d"}
    assert actions == {"amends-seed"}
    assert documents["d"]["hop"] == 1


def test_provision_domain_decision_keeps_ambiguous_content_unresolved():
    assert _provision_content_terms("Chế độ tiền lương đối với công chức, viên chức") == []
    assert (
        _provision_content_terms(
            "Tiêu chuẩn chức danh kiểm định kỹ thuật an toàn lao động",
            "Quy định mã số và tiêu chuẩn chức danh nghề nghiệp viên chức",
        )
        == []
    )
    assert (
        _provision_content_terms(
            "Kinh phí thực hiện cải cách tiền lương",
            "Chính sách đối với cán bộ, công chức, viên chức và người lao động",
        )
        == []
    )
    assert (
        _provision_content_terms(
            "Dẫn chiếu Bộ luật lao động",
            "Chế độ tiền lương đối với cán bộ, công chức, viên chức",
        )
        == []
    )
    assert _provision_content_terms(
        "Điều chỉnh trợ cấp bảo hiểm xã hội",
        "Điều chỉnh trợ cấp bảo hiểm xã hội đối với cán bộ xã đã nghỉ việc",
    ) == ["bảo hiểm xã hội"]
    assert _provision_content_terms("Tiền lương của người lao động") == [
        "người lao động",
        "tiền lương",
    ]
    assert _provision_domain_decision(True, [], []) == (
        "IN_SCOPE_WHOLE_DOCUMENT_ANCHOR",
        True,
    )
    assert _provision_domain_decision(False, ["action-1"], []) == (
        "IN_SCOPE_VERIFIED_ACTION_PATH",
        True,
    )
    assert _provision_domain_decision(False, [], ["hợp đồng lao động"]) == (
        "IN_SCOPE_PROVISION_TEXT_SOURCE",
        True,
    )
    assert _provision_domain_decision(False, [], []) == (
        "UNRESOLVED_PROVISION_SCOPE",
        False,
    )


def test_scope_review_requires_strong_structural_and_exact_target_evidence():
    parent = {
        "provision_id": "parent",
        "parent_id": None,
        "domain_decision": "IN_SCOPE_PROVISION_TEXT_SOURCE",
        "matched_content_terms": ["hợp đồng lao động"],
    }
    child = {"provision_id": "child", "parent_id": "parent"}
    decisions = {"parent": parent, "child": child}

    assert _structural_context_source(child, decisions, "Quy định về hợp đồng lao động") == "parent"
    assert (
        _structural_context_source(
            child,
            decisions,
            "Nâng bậc lương đối với cán bộ, công chức, viên chức và người lao động",
        )
        is None
    )
    assert _transition_domain_decision(False, True, ["hợp đồng lao động"]) == (
        "IN_SCOPE_TARGET_PROVISION_SOURCE",
        True,
    )
    assert _transition_domain_decision(False, False, ["hợp đồng lao động"]) == (
        "DEFERRED_BOUNDARY_PENDING_VERIFIED_RELATION",
        False,
    )
    assert _transition_domain_decision(False, False, []) == (
        "OUT_OF_SCOPE_TARGET_PROVISION_REVIEWED",
        False,
    )
