import hashlib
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


def test_domain_scope_binds_source_function_facts_to_manifest_path():
    parameters = inspect.signature(build_domain_scope).parameters
    assert "source_function_facts_path" in parameters
    assert "source_manifest_path" in parameters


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


def test_non_whitelisted_ancestor_inheritance_requires_nearest_direct_source_domain():
    provisions = {
        "root": {"provision_id": "root", "parent_id": None},
        "nearest": {"provision_id": "nearest", "parent_id": "root"},
        "child": {"provision_id": "child", "parent_id": "nearest"},
    }
    decisions = {"root": "HDLD_LIFECYCLE", "nearest": "BHXH_HDLD"}
    helper = domain_scope_module._inherit_ancestor_domain
    assert (
        helper(
            "child",
            provisions,
            decisions,
            require_direct_source_context=True,
            direct_source_domains={"root": "HDLD_LIFECYCLE"},
        )
        is None
    )
    assert (
        helper(
            "child",
            provisions,
            decisions,
            require_direct_source_context=True,
            direct_source_domains={"nearest": "BHXH_HDLD", "root": "HDLD_LIFECYCLE"},
        )
        == "BHXH_HDLD"
    )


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


def test_specific_nonlabor_metadata_resolves_only_unclassified_local_content():
    investment_title = "Luật Đầu tư quy định hoạt động đầu tư từ các quỹ"
    finance_title = "Nghị định quy định cơ chế tài chính về bảo hiểm xã hội và bảo hiểm thất nghiệp"
    assert _official_metadata_out_of_scope(
        investment_title,
        "Gửi tiền tại ngân hàng thương mại.",
        allow_specific_topic=True,
    )
    assert _official_metadata_out_of_scope(
        finance_title,
        "Quản lý, sử dụng và hạch toán các quỹ.",
        allow_specific_topic=True,
    )
    assert not _official_metadata_out_of_scope(
        investment_title,
        "Người sử dụng lao động đóng bảo hiểm xã hội theo hợp đồng lao động.",
        allow_specific_topic=True,
    )
    assert not _official_metadata_out_of_scope(
        "Bộ luật Lao động về giao dịch điện tử trong lĩnh vực bảo hiểm xã hội",
        "Điều khoản chưa phân loại.",
        allow_specific_topic=True,
    )
    assert not _official_metadata_out_of_scope(
        investment_title,
        "",
        allow_specific_topic=True,
    )
    assert not _official_metadata_out_of_scope(
        "Văn bản chưa xác định",
        "Quy định chung về bảo hiểm xã hội.",
        allow_specific_topic=True,
    )


def test_domain_scope_specific_metadata_preserves_ancestor_and_conflict_gates(
    tmp_path, monkeypatch
):
    scope_path = tmp_path / "scope.json"
    scope_path.write_text(
        json.dumps({"schema_version": 2, "timezone": "Asia/Ho_Chi_Minh"}),
        encoding="utf-8",
    )
    investment_title = "Luật Đầu tư quy định hoạt động đầu tư từ các quỹ"
    documents = [
        {"document_id": "investment", "title": investment_title},
        {"document_id": "company-law", "title": "Luật Doanh nghiệp"},
        {"document_id": "unknown", "title": "Văn bản chưa xác định"},
        {"document_id": "laborish", "title": "Nghị định về phụ cấp cho người lao động"},
        {"document_id": "labor-core", "title": "Văn bản hợp nhất 4753/VBHN-BLĐTBXH"},
        {
            "document_id": "bhtn-law",
            "title": "Nghị định hướng dẫn Luật Bảo hiểm xã hội về bảo hiểm thất nghiệp",
        },
    ]
    provisions = [
        {
            "provision_id": "ancestor",
            "document_id": "investment",
            "parent_id": None,
            "source_node_candidate_id": "investment-ancestor-node",
        },
        {
            "provision_id": "child",
            "document_id": "investment",
            "parent_id": "ancestor",
            "source_node_candidate_id": "investment-child-node",
        },
        {
            "provision_id": "unlinked-ancestor",
            "document_id": "investment",
            "parent_id": None,
        },
        {
            "provision_id": "unlinked-child",
            "document_id": "investment",
            "parent_id": "unlinked-ancestor",
        },
        {"provision_id": "fund", "document_id": "investment", "parent_id": None},
        {"provision_id": "conflict", "document_id": "investment", "parent_id": None},
        {"provision_id": "generic", "document_id": "unknown", "parent_id": None},
        {
            "provision_id": "labor-root",
            "document_id": "laborish",
            "parent_id": None,
            "source_node_candidate_id": "labor-root-node",
        },
        {
            "provision_id": "labor-child",
            "document_id": "laborish",
            "parent_id": "labor-root",
            "source_node_candidate_id": "labor-child-node",
        },
        {
            "provision_id": "labor-other-contract",
            "document_id": "laborish",
            "parent_id": "labor-root",
        },
        {
            "provision_id": "empty-clause",
            "document_id": "unknown",
            "parent_id": None,
            "node_type": "CLAUSE",
        },
        {
            "provision_id": "empty-article",
            "document_id": "unknown",
            "parent_id": None,
            "node_type": "ARTICLE",
        },
        {
            "provision_id": "empty-bhtn-article",
            "document_id": "bhtn-law",
            "parent_id": None,
            "node_type": "ARTICLE",
        },
        {
            "provision_id": "empty-parent",
            "document_id": "labor-core",
            "parent_id": None,
            "node_type": "ARTICLE",
            "source_node_candidate_id": "empty-parent-node",
        },
        {
            "provision_id": "generic-child",
            "document_id": "labor-core",
            "parent_id": "empty-parent",
            "node_type": "POINT",
            "source_node_candidate_id": "generic-child-node",
        },
        {
            "provision_id": "source-heading-worker-pay",
            "document_id": "company-law",
            "parent_id": None,
            "node_type": "ARTICLE",
            "source_node_candidate_id": "company-law-worker-pay-node",
        },
        {
            "provision_id": "provision-status-unknown",
            "document_id": "unknown",
            "parent_id": None,
            "node_type": "CLAUSE",
            "source_node_candidate_id": "provision-status-unknown-node",
            "verification_status": "UNKNOWN",
        },
    ]
    versions = [
        {
            "version_id": "ancestor-v1",
            "provision_id": "ancestor",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Người sử dụng lao động đóng bảo hiểm xã hội theo hợp đồng lao động.",
        },
        {
            "version_id": "child-v1",
            "provision_id": "child",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Thời gian đóng được xác nhận theo hồ sơ.",
        },
        {
            "version_id": "unlinked-ancestor-v1",
            "provision_id": "unlinked-ancestor",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Người sử dụng lao động đóng bảo hiểm xã hội theo hợp đồng lao động.",
        },
        {
            "version_id": "unlinked-child-v1",
            "provision_id": "unlinked-child",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Thời gian đóng được xác nhận theo hồ sơ.",
        },
        {
            "version_id": "fund-v1",
            "provision_id": "fund",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Gửi tiền tại ngân hàng thương mại.",
        },
        {
            "version_id": "conflict-v1",
            "provision_id": "conflict",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CONFLICT",
            "text_normalized": "Người sử dụng lao động đóng bảo hiểm xã hội theo hợp đồng lao động.",
        },
        {
            "version_id": "generic-v1",
            "provision_id": "generic",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Quy định chung về bảo hiểm xã hội.",
        },
        {
            "version_id": "labor-root-v1",
            "provision_id": "labor-root",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Người lao động giao kết hợp đồng lao động và được trả tiền lương.",
        },
        {
            "version_id": "labor-child-v1",
            "provision_id": "labor-child",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Tiền lương được xác định theo thỏa thuận.",
        },
        {
            "version_id": "labor-other-contract-v1",
            "provision_id": "labor-other-contract",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Hợp đồng thuê đất cho người lao động trong khu công nghiệp.",
        },
        {
            "version_id": "generic-child-v1",
            "provision_id": "generic-child",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "20 ngày làm việc cộng dồn kể từ ngày đầu tiên tự ý bỏ việc.",
        },
        {
            "version_id": "provision-status-unknown-v1",
            "provision_id": "provision-status-unknown",
            "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "text_normalized": "Người lao động có quyền giao kết hợp đồng lao động.",
        },
    ]
    structure_rows = [
        {
            "node_candidate_id": "labor-root-node",
            "parent_node_candidate_id": None,
            "document_id": "laborish",
            "node_type": "ARTICLE",
            "heading_text": "Giao kết hợp đồng lao động",
            "direct_content": "Người lao động giao kết hợp đồng lao động và được trả tiền lương.",
            "direct_content_sha256": hashlib.sha256(
                "Người lao động giao kết hợp đồng lao động và được trả tiền lương.".encode()
            ).hexdigest(),
            "artifact_id": "artifact-laborish",
            "source_content_sha256": "e" * 64,
            "source_locator": "$.data.documentContent.content.html_elements[20]",
        },
        {
            "node_candidate_id": "labor-child-node",
            "parent_node_candidate_id": "labor-root-node",
            "document_id": "laborish",
            "node_type": "CLAUSE",
            "heading_text": "Khoản 1",
            "direct_content": "Tiền lương được xác định theo thỏa thuận.",
            "direct_content_sha256": hashlib.sha256(
                "Tiền lương được xác định theo thỏa thuận.".encode()
            ).hexdigest(),
            "artifact_id": "artifact-laborish",
            "source_content_sha256": "e" * 64,
            "source_locator": "$.data.documentContent.content.html_elements[21]",
        },
        {
            "node_candidate_id": "investment-ancestor-node",
            "parent_node_candidate_id": None,
            "document_id": "investment",
            "node_type": "ARTICLE",
            "heading_text": "Nghĩa vụ đóng bảo hiểm xã hội theo hợp đồng lao động",
            "direct_content": "Người sử dụng lao động đóng bảo hiểm xã hội theo hợp đồng lao động.",
            "direct_content_sha256": hashlib.sha256(
                "Người sử dụng lao động đóng bảo hiểm xã hội theo hợp đồng lao động.".encode()
            ).hexdigest(),
            "artifact_id": "artifact-investment",
            "source_content_sha256": "d" * 64,
            "source_locator": "$.data.documentContent.content.html_elements[10]",
        },
        {
            "node_candidate_id": "investment-child-node",
            "parent_node_candidate_id": "investment-ancestor-node",
            "document_id": "investment",
            "node_type": "POINT",
            "heading_text": "a)",
            "direct_content": "Thời gian đóng được xác nhận theo hồ sơ.",
            "direct_content_sha256": hashlib.sha256(
                "Thời gian đóng được xác nhận theo hồ sơ.".encode()
            ).hexdigest(),
            "artifact_id": "artifact-investment",
            "source_content_sha256": "d" * 64,
            "source_locator": "$.data.documentContent.content.html_elements[11]",
        },
        {
            "node_candidate_id": "empty-parent-node",
            "parent_node_candidate_id": None,
            "document_id": "labor-core",
            "node_type": "ARTICLE",
            "heading_text": "Điều 31. Kỷ luật sa thải đối với người lao động tự ý bỏ việc",
            "direct_content": "",
            "direct_content_sha256": None,
            "artifact_id": "artifact-labor",
            "source_locator": "$.data.documentContent.content.html_elements[1]",
        },
        {
            "node_candidate_id": "generic-child-node",
            "parent_node_candidate_id": "empty-parent-node",
            "document_id": "labor-core",
            "node_type": "POINT",
            "heading_text": "b)",
            "direct_content": "20 ngày làm việc cộng dồn kể từ ngày đầu tiên tự ý bỏ việc.",
            "direct_content_sha256": hashlib.sha256(
                "20 ngày làm việc cộng dồn kể từ ngày đầu tiên tự ý bỏ việc.".encode()
            ).hexdigest(),
            "artifact_id": "artifact-labor",
            "source_locator": "$.data.documentContent.content.html_elements[2]",
        },
        {
            "node_candidate_id": "company-law-worker-pay-node",
            "parent_node_candidate_id": None,
            "document_id": "company-law",
            "node_type": "ARTICLE",
            "heading_text": "Doanh nghiệp phải trả tiền lương cho người lao động theo thỏa thuận.",
            "direct_content": "",
            "direct_content_sha256": None,
            "artifact_id": "artifact-company-law",
            "source_content_sha256": "f" * 64,
            "source_locator": "$.data.documentContent.content.html_elements[30]",
        },
        {
            "node_candidate_id": "provision-status-unknown-node",
            "parent_node_candidate_id": None,
            "document_id": "unknown",
            "node_type": "CLAUSE",
            "heading_text": "Khoản 1",
            "direct_content": "Người lao động có quyền giao kết hợp đồng lao động.",
            "direct_content_sha256": hashlib.sha256(
                "Người lao động có quyền giao kết hợp đồng lao động.".encode()
            ).hexdigest(),
            "artifact_id": "artifact-unknown",
            "source_content_sha256": "0" * 64,
            "source_locator": "$.data.documentContent.content.html_elements[31]",
        },
    ]
    inputs = {
        "documents.jsonl": documents,
        "provision_identities.jsonl": provisions,
        "provision_versions.jsonl": versions,
        "structure_candidates.jsonl": structure_rows,
        "normative_provision_versions.jsonl": [],
        "normative_legislative_actions.jsonl": [],
        "normative_effectivity_intervals.jsonl": [],
    }
    monkeypatch.setattr(domain_scope_module, "_scope_hash", lambda _path: ({}, "a" * 64))
    monkeypatch.setattr(
        domain_scope_module,
        "load_catalog",
        lambda _path: (
            {"snapshot_cutoff": "2026-09-04", "catalog_lineage": {"scope_config_sha256": "a" * 64}},
            "c" * 64,
        ),
    )
    monkeypatch.setattr(domain_scope_module, "_stage_check", lambda *_args: None)
    monkeypatch.setattr(
        domain_scope_module,
        "_load_jsonl",
        lambda path: inputs.get(path.name, []),
    )
    monkeypatch.setattr(domain_scope_module, "_sha256", lambda _path: "b" * 64)
    monkeypatch.setattr(domain_scope_module, "_verified_boundary_rows", lambda *_args: [])
    identity_dir = tmp_path / "identity"
    identity_dir.mkdir()
    (identity_dir / "documents.jsonl").write_text("{}\n", encoding="utf-8")
    (identity_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": "c" * 64,
                "identity_run_id": "identity-run",
                "output_sha256": {"documents.jsonl": "b" * 64},
            }
        ),
        encoding="utf-8",
    )
    structure_dir = tmp_path / "structure"
    structure_dir.mkdir()
    (structure_dir / "structure_candidates.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in structure_rows),
        encoding="utf-8",
    )
    (structure_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": "2026-09-04",
                "catalog_sha256": "c" * 64,
                "input_identity_run_id": "identity-run",
                "input_identity_documents_sha256": "b" * 64,
                "output_sha256": {"structure_candidates.jsonl": "b" * 64},
            }
        ),
        encoding="utf-8",
    )

    build_domain_scope(
        scope_path,
        tmp_path / "catalog.json",
        identity_dir,
        tmp_path / "adjudication",
        tmp_path / "reconstruction",
        tmp_path / "promotion",
        tmp_path / "out",
        structure_dir=structure_dir,
    )
    decisions = {
        row["provision_id"]: row["domain_decision"]
        for row in map(
            json.loads,
            (tmp_path / "out" / "provision_domain_decisions.jsonl")
            .read_text(encoding="utf-8")
            .splitlines(),
        )
    }
    assert decisions == {
        "ancestor": "BHXH_HDLD",
        "child": "BHXH_HDLD",
        "unlinked-ancestor": "BHXH_HDLD",
        "unlinked-child": "OUT_OF_SCOPE",
        "conflict": "UNKNOWN",
        "fund": "OUT_OF_SCOPE",
        "generic": "UNKNOWN",
        "labor-root": "HDLD_LIFECYCLE",
        "labor-child": "HDLD_LIFECYCLE",
        "labor-other-contract": "UNKNOWN",
        "empty-clause": "OUT_OF_SCOPE",
        "empty-article": "OUT_OF_SCOPE",
        "empty-bhtn-article": "OUT_OF_SCOPE",
        "empty-parent": "OUT_OF_SCOPE",
        "generic-child": "HDLD_LIFECYCLE",
        "source-heading-worker-pay": "HDLD_LIFECYCLE",
        "provision-status-unknown": "UNKNOWN",
    }
    rows_by_id = {
        row["provision_id"]: row
        for row in map(
            json.loads,
            (tmp_path / "out" / "provision_domain_decisions.jsonl")
            .read_text(encoding="utf-8")
            .splitlines(),
        )
    }
    assert rows_by_id["child"]["domain_decision_basis"] == "STRUCTURAL_ANCESTOR_CONTEXT"
    assert rows_by_id["child"]["domain_context_source_node_candidate_id"] == (
        "investment-ancestor-node"
    )
    assert rows_by_id["unlinked-child"]["domain_decision_basis"] == (
        "OFFICIAL_METADATA_OUT_OF_SCOPE"
    )
    assert (
        rows_by_id["generic-child"]["domain_decision_basis"]
        == "STRUCTURAL_LABOR_DISCIPLINE_CONTEXT"
    )
    assert rows_by_id["generic-child"]["domain_context_source_node_candidate_id"] == (
        "empty-parent-node"
    )
    assert rows_by_id["empty-parent"]["domain_decision_basis"] == "NO_RETRIEVABLE_CONTENT"
    assert rows_by_id["source-heading-worker-pay"]["domain_decision_basis"] == (
        "FUNCTIONAL_WORKER_REMUNERATION"
    )
    run = json.loads((tmp_path / "out" / "run.json").read_text(encoding="utf-8"))
    assert run["counts"]["unknown_with_text"] == 4
    assert run["counts"]["unknown_no_content_structural"] == 0
    assert run["counts"]["unknown_no_content_article"] == 0
    assert run["inputs"]["structure_candidates.jsonl"] == "b" * 64


def test_specific_outside_titles_do_not_suppress_local_labor_provisions():
    education_title = "Luật Giáo dục số 38/2005/QH11"
    vocational_text = "Giáo dục nghề nghiệp có trung cấp chuyên nghiệp và dạy nghề."
    assert _official_metadata_out_of_scope(
        education_title, vocational_text, allow_specific_topic=True
    )

    labor_text = "Người lao động có quyền giao kết hợp đồng lao động và được trả tiền lương đầy đủ."
    assert classify_provision(labor_text, education_title) == "HDLD_LIFECYCLE"
    assert not _official_metadata_out_of_scope(
        education_title, labor_text, allow_specific_topic=True
    )
    assert _official_metadata_out_of_scope(
        "Thông tư về giao dịch điện tử trong lĩnh vực bảo hiểm xã hội và bảo hiểm thất nghiệp",
        "Quỹ bảo hiểm xã hội được đầu tư vào trái phiếu theo quy định.",
        allow_specific_topic=True,
    )


def test_specialized_bhyt_title_stays_out_for_incidental_bhxh_mention():
    title = "Nghị định số 70/2015/NĐ-CP quy định chi tiết Luật Bảo hiểm y tế"
    text = "Mẫu thẻ và phôi thẻ bảo hiểm y tế do Bảo hiểm xã hội Việt Nam phát hành và quản lý."
    assert classify_provision(text, title) == "UNKNOWN"
    assert _official_metadata_out_of_scope(title, text, allow_specific_topic=True)
    assert not _official_metadata_out_of_scope(
        title,
        "Người sử dụng lao động đóng bảo hiểm xã hội theo hợp đồng lao động.",
        allow_specific_topic=True,
    )


def test_organization_and_vocational_certificate_titles_are_specific_outside_scope():
    assert _official_metadata_out_of_scope(
        "Nghị định quy định chức năng, nhiệm vụ, quyền hạn và cơ cấu tổ chức của Bộ Lao động - "
        "Thương binh và Xã hội",
        "Điều khoản thi hành.",
        allow_specific_topic=True,
    )
    assert _official_metadata_out_of_scope(
        "Thông tư quy định tổ chức và quản lý việc đánh giá, cấp chứng chỉ kỹ năng nghề quốc gia",
        "Điều khoản thi hành.",
        allow_specific_topic=True,
    )
    assert not _official_metadata_out_of_scope(
        "Thông tư quy định tổ chức và quản lý việc đánh giá, cấp chứng chỉ kỹ năng nghề quốc gia",
        "Người sử dụng lao động giao kết hợp đồng lao động với người lao động.",
        allow_specific_topic=True,
    )
    assert classify_provision("Người sử dụng lao động.") == "UNKNOWN"
    assert _official_metadata_out_of_scope(
        "Thông tư quy định tổ chức và quản lý việc đánh giá, cấp chứng chỉ kỹ năng nghề quốc gia",
        "Người sử dụng lao động.",
        allow_specific_topic=True,
    )


def test_contextual_bhtn_title_requires_topic_specific_local_evidence():
    title = (
        "Văn bản hợp nhất quy định giao dịch điện tử trong lĩnh vực bảo hiểm xã hội, "
        "bảo hiểm y tế và bảo hiểm thất nghiệp"
    )
    assert classify_provision("Hồ sơ bảo hiểm xã hội điện tử", title) == "UNKNOWN"
    assert classify_provision("Hồ sơ sau khi chấm dứt hợp đồng", title) == "UNKNOWN"
    assert classify_provision("Hồ sơ hưởng trợ cấp thất nghiệp", title) == "BHTN_TERMINATION"


def test_bhtn_single_domain_title_routing_requires_explicit_law_scope():
    assert (
        _official_metadata_domain(
            "Nghị định hướng dẫn Luật Bảo hiểm xã hội về bảo hiểm thất nghiệp"
        )
        == "BHTN_TERMINATION"
    )
    assert _official_metadata_domain("Nghị định về bảo hiểm xã hội và bảo hiểm thất nghiệp") is None
    assert _official_metadata_domain("Luật BHXH và BHTN về bảo hiểm thất nghiệp") is None


def test_ancestor_compatibility_rejects_other_contracts_and_financial_bhtn_children():
    compatible = domain_scope_module._ancestor_child_compatible
    assert not compatible("Hợp đồng thuê đất cho người lao động", "HDLD_LIFECYCLE")
    assert not compatible("Hồ sơ trái phiếu gửi tiền tại ngân hàng", "BHTN_TERMINATION")
    assert not compatible("Đóng, mở tài khoản ngân hàng để đầu tư quỹ", "BHXH_HDLD")
    assert compatible("Người sử dụng lao động đóng BHXH qua tài khoản ngân hàng", "BHXH_HDLD")
    assert compatible("Người lao động giao kết hợp đồng lao động theo thỏa thuận", "HDLD_LIFECYCLE")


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


@pytest.mark.parametrize(
    ("title", "heading", "expected_domain"),
    [
        (
            (
                "Nghị định số 196-CP quy định chi tiết thi hành một số điều của Bộ luật Lao động "
                "về thỏa ước lao động tập thể"
            ),
            (
                "Điều 9.- Bộ trưởng Lao động - Thương binh và Xã hội chịu trách nhiệm "
                "thi hành nhiệm vụ này."
            ),
            "HDLD_LIFECYCLE",
        ),
        (
            (
                "Nghị định số 195-CP quy định chi tiết và hướng dẫn thi hành một số điều của "
                "Bộ luật Lao động về thời giờ làm việc, thời giờ nghỉ ngơi"
            ),
            (
                "Điều 17. - Bộ trưởng Lao động - Thương binh và Xã hội chịu trách nhiệm "
                "thi hành nhiệm vụ này."
            ),
            "HDLD_LIFECYCLE",
        ),
        (
            "Nghị định số 43/CP quy định tạm thời chế độ bảo hiểm xã hội",
            (
                "Điều 5. - Bộ trưởng Lao động - Thương binh và Xã hội chịu trách nhiệm "
                "thi hành nhiệm vụ này."
            ),
            "BHXH_HDLD",
        ),
        (
            "Thông tư số 02/2011/TT-BLĐTBXH hướng dẫn một số quy định về bảo hiểm xã hội",
            "Điều 30. - Trách nhiệm thi hành Nghị định này.",
            "BHXH_HDLD",
        ),
    ],
)
def test_signature_only_implementation_nodes_precede_labor_metadata_fallback(
    title, heading, expected_domain
):
    direct_content = "THỦ TƯỚNG (Đã ký) Nguyễn Tấn Dũng"
    node = {
        "node_candidate_id": "signature-only-implementation",
        "node_type": "ARTICLE",
        "heading_text": heading,
        "direct_content": direct_content,
    }

    assert _official_metadata_domain(title) == expected_domain
    assert domain_scope_module._local_functional_outside_guard(
        title, direct_content, [node], source_node_has_children=False
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_EFFECTIVITY_OR_IMPLEMENTATION_ONLY",
        "signature-only-implementation",
    )


@pytest.mark.parametrize("heading", ["THỦ TƯỚNG", "KT. BỘ TRƯỞNG", "Điều 9.-", "Điều 9. -", ""])
def test_signature_only_leaf_with_signer_bare_or_blank_heading_is_structural(heading):
    node = {
        "node_candidate_id": "signature-only-structure",
        "node_type": "ARTICLE",
        "heading_text": heading,
        "direct_content": "THỦ TƯỚNG (Đã ký) Nguyễn Tấn Dũng",
    }

    assert domain_scope_module._local_functional_outside_guard(
        "Văn bản chưa xác định", node["direct_content"], [node], source_node_has_children=False
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_STRUCTURAL_SUPPORT_ONLY",
        "signature-only-structure",
    )


def test_signature_guard_preserves_substantive_content_headings_and_aggregates():
    direct_content = (
        "Người sử dụng lao động phải trả tiền lương cho người lao động theo hợp đồng lao động. "
        "THỦ TƯỚNG (Đã ký) Nguyễn Tấn Dũng"
    )
    substantive = {
        "node_candidate_id": "substantive-with-signature-footer",
        "node_type": "ARTICLE",
        "heading_text": "Điều 1. Tiền lương theo hợp đồng lao động",
        "direct_content": direct_content,
    }
    assert not domain_scope_module._signature_only_direct_content(direct_content)
    assert (
        domain_scope_module._local_functional_outside_guard(
            "Bộ luật Lao động", direct_content, [substantive], source_node_has_children=False
        )
        is None
    )

    aggregate = {
        "node_candidate_id": "aggregate-with-child",
        "node_type": "ARTICLE",
        "heading_text": "Điều 9.-",
        "direct_content": "THỦ TƯỚNG (Đã ký) Nguyễn Tấn Dũng",
    }
    assert (
        domain_scope_module._local_functional_outside_guard(
            "Văn bản chưa xác định",
            aggregate["direct_content"],
            [aggregate],
            source_node_has_children=True,
        )
        is None
    )

    substantive_heading = {
        "node_candidate_id": "substantive-heading-signature-body",
        "node_type": "ARTICLE",
        "heading_text": "Điều 4. Quyền và nghĩa vụ trong hợp đồng lao động",
        "direct_content": "THỦ TƯỚNG (Đã ký) Nguyễn Tấn Dũng",
    }
    assert (
        domain_scope_module._local_functional_outside_guard(
            "Văn bản chưa xác định",
            substantive_heading["direct_content"],
            [substantive_heading],
            source_node_has_children=False,
        )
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


def test_classifier_recognizes_explicit_employee_wage_contract_obligations():
    text = (
        "Tiền lương, phụ cấp của người lao động được ghi trong hợp đồng theo thỏa thuận "
        "với Giám đốc."
    )
    assert classify_provision(text) == "HDLD_LIFECYCLE"
    assert classify_provision(text, verification_status="CONFLICT") == "UNKNOWN"
    assert (
        classify_provision("Mức tiền lương tham chiếu được dùng để tính chế độ theo quy định.")
        == "UNKNOWN"
    )
    assert (
        classify_provision(
            "Chứng chỉ kỹ năng nghề quốc gia là căn cứ cho người sử dụng lao động khi tuyển dụng, "
            "bố trí công việc, trả lương phù hợp."
        )
        == "UNKNOWN"
    )
    assert (
        classify_provision(
            "Người lao động ký hợp đồng tín dụng để vay vốn; tiền lương tham chiếu theo quy định."
        )
        == "UNKNOWN"
    )


def test_labor_contract_word_order_is_signal_but_civil_service_pay_is_not():
    text = (
        "Lao động hợp đồng đã được xếp lương theo ngạch, bậc trong cơ quan nhà nước "
        "và đơn vị sự nghiệp."
    )
    assert classify_provision(text) == "HDLD_LIFECYCLE"
    assert domain_scope_module._registry_local_domain(text, ["HDLD_LIFECYCLE"]) == (
        "HDLD_LIFECYCLE"
    )
    assert "hợp đồng lao động" in domain_scope_module._strong_title_terms("Lao động hợp đồng")
    assert classify_provision("Cán bộ, công chức được xếp lương theo ngạch, bậc.") == "UNKNOWN"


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


def test_regional_allowance_anchor_must_share_artifact_and_source_hash():
    close_scope = domain_scope_module._functional_scope_closure
    title = "Thông tư quy định mức phụ cấp khu vực"
    own = {
        "node_candidate_id": "schedule-row",
        "artifact_id": "artifact-a",
        "source_content_sha256": "a" * 64,
        "heading_text": "Huyện Kim Bảng",
        "direct_content": "Mức phụ cấp khu vực có hệ số 0,2.",
    }
    worker_anchor = {
        "node_candidate_id": "contract-worker-rule",
        "artifact_id": "artifact-a",
        "source_content_sha256": "a" * 64,
        "heading_text": "Đối tượng áp dụng",
        "direct_content": (
            "Lao động hợp đồng được xếp lương theo bảng lương do Nhà nước quy định."
        ),
    }

    mismatch = close_scope(
        title,
        own["direct_content"],
        [own],
        [{**worker_anchor, "artifact_id": "artifact-b"}],
    )
    assert mismatch is None

    match = close_scope(title, own["direct_content"], [own], [worker_anchor])
    assert match == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_CONTRACT_WORKER_ALLOWANCE_TABLE",
        "contract-worker-rule",
    )

    regional_row = {
        "node_candidate_id": "regional-place-row",
        "artifact_id": "artifact-a",
        "source_content_sha256": "a" * 64,
        "heading_text": "Huyện Kim Bảng",
        "direct_content": "Huyện Kim Bảng, hệ số phụ cấp khu vực 0,2.",
    }
    table_heading = {
        "node_candidate_id": "regional-table-heading",
        "artifact_id": "artifact-a",
        "source_content_sha256": "a" * 64,
        "heading_text": "Phụ cấp khu vực của địa phương, đơn vị",
        "direct_content": "",
    }
    match = close_scope(
        "Thông tư về phụ cấp khu vực",
        regional_row["direct_content"],
        [regional_row, table_heading],
        [worker_anchor],
    )
    assert match == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_CONTRACT_WORKER_ALLOWANCE_TABLE",
        "contract-worker-rule",
    )
    assert (
        close_scope(
            "Thông tư về phụ cấp khu vực",
            "Huyện Kim Bảng",
            [{**regional_row, "direct_content": ""}, table_heading],
            [worker_anchor],
        )
        is None
    )


def test_scoped_labor_subtree_resolves_generic_operational_children():
    close_scope = domain_scope_module._functional_scope_closure
    cases = [
        ("Chương II. Hợp đồng lao động", "Hợp đồng được giao kết bằng văn bản."),
        ("Chương IV. Tiền lương", "Việc thanh toán được thực hiện theo kỳ."),
        ("Chương V. Thỏa ước lao động tập thể", "Thời hạn và hiệu lực của thỏa thuận."),
        ("Chương VI. Tranh chấp lao động", "Kiện toàn Hội đồng trọng tài lao động."),
    ]
    for index, (heading, own_text) in enumerate(cases):
        own = {
            "node_candidate_id": f"own-{index}",
            "heading_text": "Khoản 1",
            "direct_content": own_text,
        }
        parent = {
            "node_candidate_id": f"parent-{index}",
            "heading_text": heading,
            "direct_content": "",
        }
        document_nodes = []
        if "Tiền lương" in heading:
            own |= {
                "artifact_id": "source-artifact",
                "source_content_sha256": "d" * 64,
                "node_type": "CLAUSE",
                "parent_node_candidate_id": f"parent-{index}",
            }
            parent |= {
                "artifact_id": "source-artifact",
                "source_content_sha256": "d" * 64,
                "node_type": "SECTION",
            }
            document_nodes.append(
                {
                    "node_candidate_id": "worker-pay-anchor",
                    "artifact_id": "source-artifact",
                    "source_content_sha256": "d" * 64,
                    "parent_node_candidate_id": f"parent-{index}",
                    "heading_text": "Đối tượng áp dụng",
                    "direct_content": (
                        "Lao động hợp đồng được trả lương theo bảng lương do Nhà nước quy định."
                    ),
                }
            )
        result = close_scope("Văn bản chưa xác định", own_text, [own, parent], document_nodes)
        assert result is not None
        assert result[0] == "HDLD_LIFECYCLE"
        assert result[2] == parent["node_candidate_id"]

    own = {
        "node_candidate_id": "effectivity-own",
        "heading_text": "Điều 1",
        "direct_content": "Nghị định này có hiệu lực thi hành kể từ ngày ký.",
    }
    parent = {
        "node_candidate_id": "effectivity-parent",
        "heading_text": "Chương I. Quy định chung",
        "direct_content": "",
    }
    assert close_scope("Văn bản chưa xác định", own["direct_content"], [own, parent], []) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_EFFECTIVITY_OR_IMPLEMENTATION_ONLY",
        "effectivity-own",
    )


def test_source_heading_closure_splits_foreign_worker_rules_by_function():
    close_scope = domain_scope_module._functional_scope_closure
    cases = [
        (
            (
                "Nghị định về tuyển chọn, sử dụng và quản lý người lao động Việt Nam làm việc cho "
                "tổ chức, cá nhân nước ngoài tại Việt Nam"
            ),
            (
                "Cần gửi văn bản yêu cầu tiêu chuẩn, số lượng, thời hạn cần tuyển; quyền lợi, nghĩa vụ "
                "của người lao động khi thôi việc."
            ),
            "HDLD_LIFECYCLE",
        ),
        (
            "Nghị định về cấp giấy phép lao động cho người nước ngoài làm việc tại Việt Nam",
            "Bộ Lao động - Thương binh và Xã hội ban hành và thống nhất quản lý giấy phép lao động.",
            "HDLD_LIFECYCLE",
        ),
        (
            (
                "Nghị định về tuyển chọn, sử dụng và quản lý người lao động Việt Nam làm việc cho "
                "tổ chức, cá nhân nước ngoài tại Việt Nam"
            ),
            (
                "Điều 16. Người lao động vi phạm thì bị xử phạt hành chính hoặc truy cứu trách nhiệm "
                "hình sự theo pháp luật."
            ),
            "OUT_OF_SCOPE",
        ),
        (
            (
                "Nghị định về tuyển chọn, sử dụng và quản lý người lao động Việt Nam làm việc cho "
                "tổ chức, cá nhân nước ngoài tại Việt Nam"
            ),
            "Điều 21. Các Bộ trưởng, Thủ trưởng cơ quan chịu trách nhiệm thi hành Nghị định này.",
            "OUT_OF_SCOPE",
        ),
    ]
    for index, (title, source_heading, expected) in enumerate(cases):
        node = {
            "node_candidate_id": f"source-heading-{index}",
            "heading_text": source_heading,
            "direct_content": "",
        }
        result = close_scope(title, "", [node], [])
        assert result is not None
        assert result[0] == expected


def test_retirement_scope_covers_contract_endpoint_but_not_pension_benefit():
    close_scope = domain_scope_module._functional_scope_closure
    endpoint = (
        "Người lao động đủ tuổi nghỉ hưu theo quy định tại Điều 169 của Bộ luật này, "
        "trừ trường hợp có thỏa thuận khác."
    )
    endpoint_node = {
        "node_candidate_id": "contract-retirement-endpoint",
        "heading_text": "Điều 36. Các trường hợp chấm dứt hợp đồng lao động",
        "direct_content": endpoint,
    }
    assert close_scope("Bộ luật Lao động số 45/2019/QH14", endpoint, [endpoint_node], []) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_LABOR_RETIREMENT_ENDPOINT",
        "contract-retirement-endpoint",
    )

    pension = "Mức hưởng lương hưu hằng tháng được tính theo thời gian đóng bảo hiểm xã hội."
    pension_node = {"node_candidate_id": "pension-rate", "direct_content": pension}
    assert (
        close_scope("Nghị định quy định về tuổi nghỉ hưu", pension, [pension_node], [])[0]
        == "OUT_OF_SCOPE"
    )

    retirement_age = "Tuổi nghỉ hưu của người lao động trong điều kiện lao động bình thường được xác định theo lộ trình."
    age_node = {"node_candidate_id": "retirement-age-criteria", "direct_content": retirement_age}
    assert (
        close_scope("Nghị định quy định về tuổi nghỉ hưu", retirement_age, [age_node], [])[0]
        == "HDLD_LIFECYCLE"
    )

    eligibility_context = {
        "node_candidate_id": "pension-eligibility-context",
        "heading_text": "Khoản 1",
        "direct_content": (
            "Người lao động làm công việc khai thác than trong hầm lò đủ các điều kiện sau đây "
            "thì hưởng chế độ hưu trí:"
        ),
    }
    section_context = {
        "node_candidate_id": "pension-eligibility-section",
        "heading_text": "Mục II. ĐIỀU KIỆN VÀ CHẾ ĐỘ HƯỞNG",
        "direct_content": "",
    }
    for index, criterion in enumerate(
        (
            "Đủ 50 tuổi;",
            "Có 20 năm đóng bảo hiểm xã hội, trong đó có 15 năm làm công việc khai thác than hầm lò.",
        )
    ):
        criterion_node = {
            "node_candidate_id": f"pension-eligibility-criterion-{index}",
            "heading_text": f"Điểm {index + 1}",
            "direct_content": criterion,
        }
        assert close_scope(
            "Thông tư về điều kiện hưởng chế độ hưu trí đối với người lao động làm việc trong hầm lò",
            criterion,
            [criterion_node, eligibility_context, section_context],
            [],
        ) == (
            "OUT_OF_SCOPE",
            "FUNCTIONAL_OUTSIDE_INSURANCE_BENEFIT_REGIME",
            criterion_node["node_candidate_id"],
        )

    contribution = "Người sử dụng lao động phải đóng bảo hiểm xã hội bắt buộc theo quy định."
    contribution_node = {
        "node_candidate_id": "employer-bhxh-contribution",
        "heading_text": "Điều 3. Trách nhiệm đóng bảo hiểm xã hội",
        "direct_content": contribution,
    }
    assert close_scope("Văn bản về bảo hiểm xã hội", contribution, [contribution_node], []) == (
        "BHXH_HDLD",
        "FUNCTIONAL_BHXH_RIGHT_OR_OBLIGATION",
        contribution_node["node_candidate_id"],
    )


def test_redundancy_employer_policy_duty_survives_fund_settlement_wording():
    close_scope = domain_scope_module._functional_scope_closure
    title = "Nghị định về chính sách đối với lao động dôi dư do sắp xếp lại doanh nghiệp nhà nước"
    direct_duty = (
        "Giải quyết chính sách, chế độ đối với người lao động theo quy định tại Nghị định này; "
        "thực hiện việc quyết toán kinh phí chi trả trợ cấp cho người lao động theo quy định hiện hành."
    )
    node = {"node_candidate_id": "redundancy-employer-duty", "direct_content": direct_duty}
    assert close_scope(title, direct_duty, [node], []) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_REDUNDANT_WORKER_POLICY_DUTY",
        "redundancy-employer-duty",
    )

    fund_admin = "Nguồn kinh phí được ngân sách nhà nước bố trí và quyết toán theo quy định."
    fund_node = {"node_candidate_id": "redundancy-fund-admin", "direct_content": fund_admin}
    assert close_scope(title, fund_admin, [fund_node], [])[0] == "OUT_OF_SCOPE"


def test_functional_closure_keeps_local_outside_functions_ahead_of_broad_parent():
    close_scope = domain_scope_module._functional_scope_closure
    own = {
        "node_candidate_id": "local-child",
        "artifact_id": "same-artifact",
        "source_content_sha256": "a" * 64,
        "heading_text": "Khoản 2",
        "direct_content": "Quản lý tài chính và chi phí quản lý quỹ bảo hiểm xã hội.",
    }
    parent = {
        "node_candidate_id": "broad-insurance-parent",
        "artifact_id": "same-artifact",
        "source_content_sha256": "a" * 64,
        "heading_text": "Chương II. Bảo hiểm xã hội",
        "direct_content": "",
    }
    assert close_scope("Văn bản hỗn hợp", own["direct_content"], [own, parent], []) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_INSURANCE_ADMINISTRATION",
        "local-child",
    )

    own = {
        "node_candidate_id": "inspection-child",
        "artifact_id": "same-artifact",
        "source_content_sha256": "b" * 64,
        "heading_text": "Khoản 1",
        "direct_content": "Cơ quan thanh tra kiểm tra việc chấp hành an toàn, vệ sinh lao động.",
    }
    parent = {
        "node_candidate_id": "contract-parent",
        "artifact_id": "same-artifact",
        "source_content_sha256": "b" * 64,
        "heading_text": "Chương II. Hợp đồng lao động",
        "direct_content": "",
    }
    assert close_scope("Văn bản hỗn hợp", own["direct_content"], [own, parent], [])[0] == (
        "OUT_OF_SCOPE"
    )

    pension = "Mức hưởng lương hưu hằng tháng được tính theo thời gian đóng bảo hiểm xã hội."
    pension_node = {
        "node_candidate_id": "pension-child",
        "heading_text": "Khoản 1",
        "direct_content": pension,
    }
    insurance_parent = {
        "node_candidate_id": "insurance-parent",
        "heading_text": "Chương II. Bảo hiểm xã hội",
        "direct_content": "",
    }
    assert (
        close_scope(
            "Nghị định quy định về tuổi nghỉ hưu", pension, [pension_node, insurance_parent], []
        )[0]
        == "OUT_OF_SCOPE"
    )

    medical_certificate = "Cấp giấy chứng nhận nghỉ việc hưởng bảo hiểm xã hội theo quy định."
    certificate_node = {
        "node_candidate_id": "medical-certificate-child",
        "heading_text": "Khoản 2",
        "direct_content": medical_certificate,
    }
    assert (
        close_scope("Văn bản về bảo hiểm xã hội", medical_certificate, [certificate_node], [])[0]
        == "OUT_OF_SCOPE"
    )


def test_functional_closure_keeps_scoped_labor_procedures_in():
    close_scope = domain_scope_module._functional_scope_closure
    dispute_child = {
        "node_candidate_id": "dispute-child",
        "heading_text": "Khoản 1",
        "direct_content": "Kiện toàn Hội đồng trọng tài lao động.",
    }
    dispute_parent = {
        "node_candidate_id": "dispute-parent",
        "heading_text": "Chương III. Tranh chấp lao động",
        "direct_content": "",
    }
    assert (
        close_scope(
            "Thông tư về hòa giải, trọng tài lao động",
            dispute_child["direct_content"],
            [dispute_child, dispute_parent],
            [],
        )[0]
        == "HDLD_LIFECYCLE"
    )

    payer = "Quỹ bảo hiểm xã hội chịu trách nhiệm giải quyết chế độ bảo hiểm xã hội theo quy định của Bộ Luật Lao động."
    payer_node = {
        "node_candidate_id": "payer-clause",
        "heading_text": "Khoản 3",
        "direct_content": payer,
    }
    assert close_scope(
        "Nghị định về chính sách đối với lao động dôi dư do sắp xếp lại doanh nghiệp nhà nước",
        payer,
        [payer_node],
        [],
    )[:2] == ("HDLD_LIFECYCLE", "FUNCTIONAL_REDUNDANT_WORKER_BENEFIT_PAYER")


def test_worker_remuneration_and_structural_support_have_explicit_basis():
    close_scope = domain_scope_module._functional_scope_closure
    own_text = "Người lao động thường trực 24/24 giờ được hưởng mức phụ cấp thường trực."
    own = {
        "node_candidate_id": "allowance-clause",
        "artifact_id": "allowance-artifact",
        "source_content_sha256": "c" * 64,
        "heading_text": "Khoản 3",
        "direct_content": own_text,
    }
    assert close_scope("Quyết định về chế độ phụ cấp thường trực", own_text, [own], [])[1] == (
        "FUNCTIONAL_WORKER_REMUNERATION"
    )

    own = {
        "node_candidate_id": "insurance-chapter",
        "heading_text": "Chương V",
        "direct_content": "LĨNH VỰC BẢO HIỂM XÃ HỘI",
    }
    assert close_scope("Nghị định sửa đổi nhiều lĩnh vực", own["direct_content"], [own], []) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_STRUCTURAL_SUPPORT_ONLY",
        "insurance-chapter",
    )

    loan_text = (
        "Đối tượng vay vốn Ngân hàng Phát triển được sử dụng khoản vay để trả nợ tiền lương "
        "còn nợ người lao động."
    )
    loan = {
        "node_candidate_id": "loan-program-clause",
        "heading_text": "Khoản 1",
        "direct_content": loan_text,
    }
    assert close_scope("Quyết định về chương trình tín dụng", loan_text, [loan], [])[0] == (
        "OUT_OF_SCOPE"
    )


def test_bhyt_finance_is_not_promoted_by_a_bhxh_ancestor():
    close_scope = domain_scope_module._functional_scope_closure
    text = (
        "Người lao động đóng 8% tiền lương vào quỹ bảo hiểm y tế; cơ quan bảo hiểm xã hội "
        "hướng dẫn việc quản lý khoản thu."
    )
    own = {
        "node_candidate_id": "health-finance-clause",
        "heading_text": "Khoản 1",
        "direct_content": text,
    }
    parent = {
        "node_candidate_id": "bhxh-parent",
        "heading_text": "Chương II. Bảo hiểm xã hội",
        "direct_content": "",
    }
    assert close_scope("Văn bản hỗn hợp", text, [own, parent], []) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_HEALTH_CARE_OR_FINANCE",
        "health-finance-clause",
    )

    contribution = "Người sử dụng lao động đóng bảo hiểm xã hội bắt buộc cho người lao động."
    own = {
        "node_candidate_id": "bhxh-contribution-clause",
        "heading_text": "Khoản 1",
        "direct_content": contribution,
    }
    assert close_scope("Văn bản hỗn hợp", contribution, [own], [])[0] == "BHXH_HDLD"


def test_direct_worker_pay_survives_incidental_health_and_budget_terms():
    text = (
        "Người lao động được phân công trực tại cơ sở khám bệnh, chữa bệnh 24/24 giờ "
        "được hưởng phụ cấp trực theo mức quy định, kinh phí do đơn vị chi trả."
    )
    own = {
        "node_candidate_id": "health-worker-allowance",
        "heading_text": "Khoản 4",
        "direct_content": text,
    }
    assert domain_scope_module._functional_scope_closure(
        "Quyết định về phụ cấp trực của nhân viên y tế", text, [own], []
    ) == ("HDLD_LIFECYCLE", "FUNCTIONAL_WORKER_REMUNERATION", "health-worker-allowance")

    volunteer_text = "Tình nguyện viên chống dịch được hỗ trợ tiền ăn theo ngày tham gia."
    volunteer = {
        "node_candidate_id": "volunteer-allowance",
        "heading_text": "Khoản 2",
        "direct_content": volunteer_text,
    }
    assert domain_scope_module._functional_scope_closure(
        "Quyết định về chế độ hỗ trợ người tham gia chống dịch",
        volunteer_text,
        [volunteer],
        [],
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_VOLUNTEER_ALLOWANCE",
        "volunteer-allowance",
    )


def test_capital_financing_is_not_the_underlying_worker_obligation():
    text = (
        "Hỗ trợ vốn cho doanh nghiệp nhà nước trước khi cổ phần hóa để xử lý các khoản "
        "nợ quá hạn, nợ bảo hiểm xã hội."
    )
    own = {
        "node_candidate_id": "capital-financing",
        "heading_text": "Điểm đ",
        "direct_content": text,
    }
    assert domain_scope_module._functional_scope_closure(
        "Nghị định về chuyển đổi doanh nghiệp nhà nước", text, [own], []
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_CORPORATE_CAPITAL_FINANCING",
        "capital-financing",
    )


def test_source_heading_can_close_membership_when_version_text_is_missing():
    composition = {
        "node_candidate_id": "arbitration-appointment",
        "heading_text": (
            "Chủ tịch Ủy ban nhân dân cấp tỉnh quyết định thành lập Hội đồng trọng tài lao động."
        ),
        "direct_content": "",
    }
    parent = {
        "node_candidate_id": "arbitration-context",
        "heading_text": "Chương III. Tranh chấp lao động",
        "direct_content": "",
    }
    assert domain_scope_module._functional_scope_closure(
        "Quyết định về Hội đồng trọng tài lao động", "", [composition, parent], []
    ) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_LABOR_DISPUTE_PROCEDURE",
        "arbitration-context",
    )


def test_scoped_outside_compensation_does_not_inherit_contract_worker_anchor():
    close_scope = domain_scope_module._functional_scope_closure
    worker_anchor = {
        "node_candidate_id": "unrelated-contract-worker-rule",
        "artifact_id": "same-artifact",
        "source_content_sha256": "a" * 64,
        "heading_text": "Đối tượng áp dụng",
        "direct_content": "Lao động hợp đồng được xếp lương theo bảng lương do Nhà nước quy định.",
    }

    business_text = (
        "Thù lao do công ty cổ phần, công ty trách nhiệm hữu hạn hai thành viên trở lên chi trả;"
    )
    business = {"node_candidate_id": "capital-remuneration", "direct_content": business_text}
    capital_role = {
        "node_candidate_id": "capital-role",
        "heading_text": (
            "Người đại diện phần vốn nhà nước tại công ty được hưởng tiền lương, thù lao, "
            "tiền thưởng và các quyền lợi khác."
        ),
    }
    assert close_scope(
        "Luật Doanh nghiệp", business_text, [business, capital_role], [worker_anchor]
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_BUSINESS_STATUTORY_ROLE_COMPENSATION",
        "capital-remuneration",
    )

    police_text = (
        "Được quy đổi 01 năm bằng 01 năm 02 tháng đối với thời gian công tác ở địa bàn có phụ cấp "
        "khu vực từ hệ số 0,7 trở lên hoặc công việc thuộc danh mục nghề, công việc nặng nhọc, "
        "độc hại, nguy hiểm theo quy định của pháp luật;"
    )
    police = {"node_candidate_id": "police-service-time", "direct_content": police_text}
    police_parent = {
        "node_candidate_id": "police-service-benefit",
        "heading_text": (
            "Sĩ quan, hạ sĩ quan có thời gian công tác ở địa bàn, ngành nghề có tính chất đặc thù "
            "được quy đổi để tính hưởng chế độ trợ cấp một lần khi thôi phục vụ trong Công an "
            "nhân dân như sau:"
        ),
    }
    assert close_scope(
        "Nghị định về chế độ đối với sĩ quan, hạ sĩ quan Công an nhân dân",
        police_text,
        [police, police_parent],
        [worker_anchor],
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_PUBLIC_SECURITY_SERVICE_BENEFIT",
        "police-service-time",
    )

    bonus_text = (
        "Thưởng cuối năm, thưởng định kỳ, thưởng đột xuất cho tập thể, cá nhân trong và ngoài "
        "đơn vị theo hiệu quả công việc và thành tích đóng góp vào hoạt động của đơn vị. Mức "
        "thưởng do Thủ trưởng đơn vị quyết định và được ghi trong Quy chế chi tiêu nội bộ của đơn vị."
    )
    bonus = {"node_candidate_id": "internal-bonus", "direct_content": bonus_text}
    savings_fund = {
        "node_candidate_id": "savings-fund-basis",
        "heading_text": (
            "Trích lập quỹ khen thưởng, phúc lợi tối đa không quá 03 tháng tiền lương và thu nhập "
            "thực tế trong năm để:"
        ),
    }
    assert close_scope(
        "Nghị định về cơ chế chi tổ chức và hoạt động bảo hiểm xã hội",
        bonus_text,
        [bonus, savings_fund],
        [worker_anchor],
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_INTERNAL_REWARD_ALLOCATION",
        "internal-bonus",
    )


def test_labor_restructuring_ground_survives_incidental_organization_term():
    text = (
        "Thay đổi cơ cấu, công nghệ tại Khoản 1 Điều 44 của Bộ luật Lao động gồm các trường hợp "
        "sau đây: a) Thay đổi cơ cấu tổ chức, tổ chức lại lao động;"
    )
    for label, capitalization in (("05-2015", "Bộ luật Lao động"), ("4753", "Bộ luật lao động")):
        own = {
            "node_candidate_id": f"restructuring-{label}",
            "heading_text": "Khoản 1",
            "direct_content": text.replace("Bộ luật Lao động", capitalization),
        }
        article = {
            "node_candidate_id": f"article-13-{label}",
            "heading_text": "Điều 13. Thay đổi cơ cấu, công nghệ và lý do kinh tế",
            "direct_content": "",
        }
        section = {
            "node_candidate_id": f"termination-section-{label}",
            "heading_text": "Mục 3",
            "direct_content": "SỬA ĐỔI, BỔ SUNG, CHẤM DỨT HỢP ĐỒNG LAO ĐỘNG",
        }
        chapter = {
            "node_candidate_id": f"contract-chapter-{label}",
            "heading_text": "Chương II",
            "direct_content": "HỢP ĐỒNG LAO ĐỘNG",
        }
        chain = [own, article, section, chapter]
        assert domain_scope_module._local_functional_outside_guard(
            "Văn bản hợp nhất Bộ luật Lao động", own["direct_content"], chain
        ) == (
            "HDLD_LIFECYCLE",
            "FUNCTIONAL_LABOR_TERMINATION_GROUND",
            own["node_candidate_id"],
        )
        result = domain_scope_module._functional_scope_closure(
            "Văn bản hợp nhất Bộ luật Lao động", own["direct_content"], chain, []
        )
        assert result is not None and result[0] == "HDLD_LIFECYCLE"


def test_aggregate_worker_protection_overrides_education_admin_but_child_stays_out():
    aggregate_text = (
        "Cơ sở giáo dục thực hiện quản lý chương trình đào tạo và bảo đảm quyền và lợi ích hợp "
        "pháp của nhà giáo, người lao động khác, kể cả trong trường hợp cơ sở bị chấm dứt hoặc "
        "buộc chấm dứt hoạt động trước thời hạn."
    )
    aggregate = {"node_candidate_id": "education-aggregate", "direct_content": aggregate_text}
    assert domain_scope_module._functional_scope_closure(
        "Luật Giáo dục đại học", aggregate_text, [aggregate], []
    ) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_WORKER_PROTECTION_ON_CLOSURE",
        "education-aggregate",
    )

    admin_text = "Hồ sơ đăng ký hoạt động giáo dục nghề nghiệp do cơ quan có thẩm quyền tiếp nhận."
    admin_child = {"node_candidate_id": "education-admin-child", "direct_content": admin_text}
    assert domain_scope_module._functional_scope_closure(
        "Luật Giáo dục đại học", admin_text, [admin_child, aggregate], []
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_ADMINISTRATION_OR_IMPLEMENTATION",
        "education-admin-child",
    )


def test_source_context_title_keeps_a_positive_functional_ancestor():
    child = {"node_candidate_id": "child", "heading_text": "Khoản 1", "direct_content": ""}
    parent_text = (
        "Bảo đảm quyền và lợi ích hợp pháp của nhà giáo, người lao động khác theo hợp đồng lao "
        "động, kể cả khi buộc chấm dứt hoạt động trước thời hạn."
    )
    parent = {
        "node_candidate_id": "worker-protection-parent",
        "heading_text": "Điều 31. Quyền của người lao động",
        "direct_content": parent_text,
    }
    assert domain_scope_module._source_context_title("Văn bản chưa phân loại", [child, parent]) == (
        f"{parent['heading_text']}\n{parent_text}"
    )


def test_inbound_permit_title_closes_generic_clause_but_exemption_stays_out():
    generic_text = "Cơ quan tiếp nhận và xem xét hồ sơ theo trình tự quy định."
    generic = {"node_candidate_id": "permit-process", "direct_content": generic_text}
    assert domain_scope_module._functional_scope_closure(
        "Nghị định về người nước ngoài làm việc tại Việt Nam và cấp giấy phép lao động",
        generic_text,
        [generic],
        [],
    ) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_INBOUND_WORK_PERMIT_INSTRUMENT",
        "permit-process",
    )

    exemption_text = (
        "Nhà ngoại giao được miễn giấy phép lao động theo quy định về cơ quan đại diện."
    )
    exemption = {"node_candidate_id": "permit-exemption", "direct_content": exemption_text}
    assert domain_scope_module._functional_scope_closure(
        "Nghị định về người nước ngoài làm việc tại Việt Nam và cấp giấy phép lao động",
        exemption_text,
        [exemption],
        [],
    ) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_PUBLIC_OFFICIAL_PERMIT_EXEMPTION",
        "permit-exemption",
    )


def test_public_career_compensation_and_worker_grade_are_separated():
    public_pay = "Công chức được hưởng phụ cấp thâm niên công vụ theo thời gian công tác."
    public_node = {"node_candidate_id": "public-pay", "direct_content": public_pay}
    assert domain_scope_module._functional_scope_closure(
        "Thông tư về phụ cấp thâm niên công vụ đối với công chức",
        public_pay,
        [public_node],
        [],
    ) == ("OUT_OF_SCOPE", "FUNCTIONAL_OUTSIDE_PUBLIC_CAREER", "public-pay")

    company_grade = "Tiêu chuẩn thi nâng ngạch viên chức chuyên môn nghiệp vụ trong doanh nghiệp."
    company_node = {"node_candidate_id": "company-grade", "direct_content": company_grade}
    assert domain_scope_module._functional_scope_closure(
        "Thông tư về thi nâng ngạch viên chức chuyên môn nghiệp vụ trong doanh nghiệp nhà nước",
        company_grade,
        [company_node],
        [],
    ) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_STATE_ENTERPRISE_WORKER_GRADE",
        "company-grade",
    )


def test_collective_agreement_amendment_uses_same_tree_target_context():
    amendment = "Sửa đổi, bổ sung khoản 1 Điều 1 Nghị định quy định về thỏa ước lao động tập thể."
    own = {
        "node_candidate_id": "amendment-clause",
        "artifact_id": "source-a",
        "source_content_sha256": "1" * 64,
        "heading_text": "Điều 1",
        "direct_content": amendment,
    }
    target = {
        "node_candidate_id": "agreement-target",
        "artifact_id": "source-a",
        "source_content_sha256": "1" * 64,
        "heading_text": "Nghị định về thỏa ước lao động tập thể",
        "direct_content": "",
    }
    assert domain_scope_module._functional_scope_closure(
        "Nghị định sửa đổi, bổ sung một số điều",
        amendment,
        [own, target],
        [],
    ) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_LABOR_SCOPE_AMENDMENT",
        "agreement-target",
    )
    unrelated_own = {**own, "direct_content": "Sửa đổi, bổ sung khoản 1 Điều 1."}
    assert (
        domain_scope_module._functional_scope_closure(
            "Nghị định sửa đổi, bổ sung một số điều",
            "Sửa đổi, bổ sung khoản 1 Điều 1.",
            [unrelated_own],
            [],
        )
        is None
    )


def test_redundancy_payer_is_in_but_funding_administration_is_out():
    close_scope = domain_scope_module._functional_scope_closure
    title = "Nghị định về chế độ đối với lao động dôi dư khi sắp xếp doanh nghiệp nhà nước"
    payer_text = (
        "Doanh nghiệp có trách nhiệm chi trả trợ cấp thôi việc cho người lao động từ "
        "nguồn kinh phí được ngân sách nhà nước bố trí."
    )
    payer = {"node_candidate_id": "payer-duty", "direct_content": payer_text}
    assert close_scope(title, payer_text, [payer], [])[0] == "HDLD_LIFECYCLE"

    fund_text = "Nguồn kinh phí được ngân sách nhà nước bố trí và hạch toán theo quy định."
    fund = {"node_candidate_id": "fund-administration", "direct_content": fund_text}
    assert close_scope(title, fund_text, [fund], [])[0] == "OUT_OF_SCOPE"


def test_labor_dispute_composition_is_in_but_support_training_is_out():
    title = "Thông tư về tổ chức Hội đồng hòa giải lao động"
    appointment = "Bổ nhiệm hòa giải viên lao động theo đề nghị của các bên."
    appointment_node = {"node_candidate_id": "mediator-appointment", "direct_content": appointment}
    assert (
        domain_scope_module._functional_scope_closure(title, appointment, [appointment_node], [])[0]
        == "HDLD_LIFECYCLE"
    )

    training = "Tổ chức tập huấn nghiệp vụ hằng năm cho hòa giải viên lao động."
    training_node = {"node_candidate_id": "mediator-training", "direct_content": training}
    assert (
        domain_scope_module._functional_scope_closure(title, training, [training_node], [])[0]
        == "OUT_OF_SCOPE"
    )


def test_metadata_nonlabor_title_requires_functional_evidence_for_exception():
    metadata_out = domain_scope_module._official_metadata_out_of_scope
    assert metadata_out(
        "Luật Doanh nghiệp",
        "Doanh nghiệp báo cáo số lượng người lao động hằng năm.",
        allow_specific_topic=True,
    )
    assert not metadata_out(
        "Luật Doanh nghiệp",
        "Người sử dụng lao động phải trả tiền lương cho người lao động theo hợp đồng lao động.",
        allow_specific_topic=True,
    )


def test_disciplinary_absence_reason_is_in_while_independent_medical_certificate_is_out():
    close_scope = domain_scope_module._functional_scope_closure
    own_text = "b) Người lao động bị ốm có giấy xác nhận của cơ sở khám bệnh, chữa bệnh."
    own = {"node_candidate_id": "absence-point", "direct_content": own_text}
    clause = {
        "node_candidate_id": "absence-clause",
        "heading_text": "Khoản 2",
        "direct_content": "Người lao động nghỉ việc có lý do chính đáng trong các trường hợp sau đây:",
    }
    article = {
        "node_candidate_id": "dismissal-article",
        "heading_text": "Điều 31. Kỷ luật sa thải đối với người lao động tự ý bỏ việc",
        "direct_content": "",
    }
    assert close_scope("Bộ luật Lao động", own_text, [own, clause, article], [])[0] == (
        "HDLD_LIFECYCLE"
    )

    certificate = "Cấp giấy chứng nhận nghỉ việc hưởng bảo hiểm xã hội theo quy định."
    certificate_node = {
        "node_candidate_id": "independent-medical-certificate",
        "direct_content": certificate,
    }
    assert close_scope("Văn bản về bảo hiểm xã hội", certificate, [certificate_node], [])[0] == (
        "OUT_OF_SCOPE"
    )


def test_branch_closure_worker_protection_and_employer_insurance_arrears_are_in():
    close_scope = domain_scope_module._functional_scope_closure
    branch_closure = (
        "Doanh nghiệp có chi nhánh đã chấm dứt hoạt động chịu trách nhiệm thực hiện các hợp đồng, "
        "thanh toán các khoản nợ, gồm cả nợ thuế của chi nhánh và tiếp tục sử dụng lao động hoặc "
        "giải quyết đủ quyền lợi hợp pháp cho người lao động đã làm việc tại chi nhánh theo quy định của pháp luật."
    )
    closure_node = {"node_candidate_id": "branch-closure", "direct_content": branch_closure}
    assert close_scope("Luật Doanh nghiệp", branch_closure, [closure_node], []) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_WORKER_RIGHTS_ON_BRANCH_CLOSURE",
        "branch-closure",
    )

    insurance_arrears = (
        "Trong thời gian tạm ngừng kinh doanh, doanh nghiệp phải nộp đủ số thuế, bảo hiểm xã hội, "
        "bảo hiểm y tế, bảo hiểm thất nghiệp còn nợ; tiếp tục thanh toán các khoản nợ, hoàn thành "
        "việc thực hiện hợp đồng đã ký với khách hàng và người lao động, trừ trường hợp doanh nghiệp, "
        "chủ nợ, khách hàng và người lao động có thỏa thuận khác."
    )
    arrears_node = {"node_candidate_id": "insurance-arrears", "direct_content": insurance_arrears}
    assert close_scope("Luật Doanh nghiệp", insurance_arrears, [arrears_node], []) == (
        "BHXH_HDLD",
        "FUNCTIONAL_EMPLOYER_INSURANCE_ARREARS",
        "insurance-arrears",
    )


def test_specific_dismissal_remedy_is_in_without_scoping_general_civil_procedure():
    close_scope = domain_scope_module._functional_scope_closure
    remedy = "Điều 107. Tạm đình chỉ thi hành quyết định sa thải người lao động."
    remedy_node = {"node_candidate_id": "dismissal-remedy", "heading_text": remedy}
    result = close_scope("Bộ luật Tố tụng dân sự", "", [remedy_node], [])
    assert result is not None and result[0] == "HDLD_LIFECYCLE"

    generic = "Tòa án yêu cầu cơ quan, tổ chức cung cấp tài liệu, chứng cứ theo quy định."
    generic_node = {"node_candidate_id": "generic-civil-procedure", "direct_content": generic}
    assert close_scope("Bộ luật Tố tụng dân sự", generic, [generic_node], []) is None


def test_university_financial_licensing_and_public_pay_functions_stay_out():
    close_scope = domain_scope_module._functional_scope_closure

    distribution = (
        "Phần còn lại, nếu phân phối cho các nhà đầu tư và người lao động của cơ sở giáo dục đại "
        "học tư thục thì phải nộp thuế theo quy định của pháp luật về thuế."
    )
    distribution_node = {
        "node_candidate_id": "surplus-distribution",
        "direct_content": distribution,
    }
    surplus_parent = {
        "node_candidate_id": "surplus-function",
        "heading_text": "Điều 20",
        "direct_content": (
            "Phần tài chính chênh lệch giữa thu và chi từ hoạt động đào tạo, nghiên cứu khoa học "
            "của cơ sở giáo dục đại học tư thục được sử dụng như sau:"
        ),
    }
    assert (
        close_scope("Luật Giáo dục đại học", distribution, [distribution_node, surplus_parent], [])[
            0
        ]
        == "OUT_OF_SCOPE"
    )

    facility = (
        "Có đất đai, cơ sở vật chất, thiết bị, ký túc xá sinh viên, cơ sở phục vụ giáo dục thể chất "
        "đáp ứng yêu cầu hoạt động đào tạo; địa điểm xây dựng bảo đảm môi trường sư phạm, an toàn "
        "cho người học, người dạy và người lao động theo nội dung dự án đã cam kết;"
    )
    facility_node = {"node_candidate_id": "facility-condition", "direct_content": facility}
    facility_parent = {
        "node_candidate_id": "licensing-condition",
        "heading_text": "Điều kiện hoạt động đào tạo",
        "direct_content": "Cơ sở giáo dục đại học được cho phép hoạt động đào tạo khi có đủ các điều kiện sau đây:",
    }
    assert (
        close_scope("Luật Giáo dục đại học", facility, [facility_node, facility_parent], [])[0]
        == "OUT_OF_SCOPE"
    )

    public_teacher_pay = (
        "Điều 71. Tiền lương. Thang, bậc lương của nhà giáo là một trong những thang, bậc lương "
        "cao nhất trong hệ thống thang, bậc lương hành chính sự nghiệp của Nhà nước."
    )
    pay_node = {
        "node_candidate_id": "administrative-teacher-pay",
        "direct_content": public_teacher_pay,
    }
    assert close_scope("Luật Nhà giáo", public_teacher_pay, [pay_node], [])[0] == "OUT_OF_SCOPE"


def test_teacher_hiring_and_transfer_functions_are_in_but_public_secondment_is_out():
    close_scope = domain_scope_module._functional_scope_closure
    recruitment = "a) Người đã làm nhiệm vụ giảng dạy, giáo dục tại vị trí việc làm phù hợp với vị trí việc làm cần tuyển dụng;"
    recruitment_node = {"node_candidate_id": "teacher-recruitment", "direct_content": recruitment}
    priority = {
        "node_candidate_id": "teacher-recruitment-priority",
        "heading_text": "3. Đối tượng được ưu tiên trong tuyển dụng bao gồm:",
        "direct_content": "",
    }
    recruitment_article = {
        "node_candidate_id": "teacher-recruitment-article",
        "heading_text": "Điều 14. Tuyển dụng nhà giáo",
        "direct_content": "",
    }
    assert close_scope(
        "Luật Nhà giáo", recruitment, [recruitment_node, priority, recruitment_article], []
    ) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_TEACHER_RECRUITMENT_ENTRY",
        "teacher-recruitment",
    )

    transfer = "a) Nhà giáo được điều động phải đáp ứng yêu cầu của vị trí việc làm sẽ đảm nhận;"
    transfer_node = {"node_candidate_id": "teacher-transfer", "direct_content": transfer}
    transfer_article = {
        "node_candidate_id": "teacher-transfer-article",
        "heading_text": "Điều 17. Điều động nhà giáo",
        "direct_content": "",
    }
    assert close_scope("Luật Nhà giáo", transfer, [transfer_node, transfer_article], [])[0] == (
        "HDLD_LIFECYCLE"
    )

    secondment = (
        "Biệt phái nhà giáo trong cơ sở giáo dục công lập thực hiện theo quy định về biệt phái "
        "viên chức của pháp luật về viên chức."
    )
    secondment_node = {
        "node_candidate_id": "public-teacher-secondment",
        "direct_content": secondment,
    }
    assert close_scope("Luật Nhà giáo", secondment, [secondment_node], []) == (
        "OUT_OF_SCOPE",
        "FUNCTIONAL_OUTSIDE_PUBLIC_TEACHER_SECONDMENT",
        "public-teacher-secondment",
    )


def test_source_function_guard_keeps_operational_sanctions_inside_mixed_titles():
    close_scope = domain_scope_module._functional_scope_closure
    outbound_title = (
        "Nghị định xử phạt vi phạm hành chính trong hoạt động đưa người lao động Việt Nam "
        "đi làm việc ở nước ngoài"
    )

    contract_fine = "Phạt tiền từ 500.000 đồng đến 2.000.000 đồng đối với hành vi này."
    contract_node = {
        "node_candidate_id": "contract-fine",
        "heading_text": "Khoản 1",
        "direct_content": contract_fine,
    }
    contract_parent = {
        "node_candidate_id": "contract-violation",
        "heading_text": "Điều 5. Vi phạm quy định về giao kết hợp đồng lao động",
        "direct_content": "",
    }
    assert close_scope(outbound_title, contract_fine, [contract_node, contract_parent], []) == (
        "HDLD_LIFECYCLE",
        "FUNCTIONAL_LABOR_CONTRACT_SANCTION",
        "contract-fine",
    )

    insurance_violation = "Đóng bảo hiểm xã hội, bảo hiểm thất nghiệp không đúng mức quy định mà không phải là trốn đóng."
    insurance_node = {
        "node_candidate_id": "insurance-contribution-violation",
        "heading_text": "Điểm b",
        "direct_content": insurance_violation,
    }
    assert close_scope(outbound_title, insurance_violation, [insurance_node], []) == (
        "BHXH_HDLD",
        "FUNCTIONAL_BHXH_RIGHT_OR_OBLIGATION",
        "insurance-contribution-violation",
    )

    osh_text = "Không tổ chức huấn luyện an toàn, vệ sinh lao động theo quy định."
    osh_node = {"node_candidate_id": "osh-violation", "direct_content": osh_text}
    assert close_scope(outbound_title, osh_text, [osh_node], [])[0] == "OUT_OF_SCOPE"

    discipline_text = "Người lao động bị ốm có giấy xác nhận của cơ sở khám bệnh, chữa bệnh."
    discipline_node = {"node_candidate_id": "discipline-absence", "direct_content": discipline_text}
    discipline_parent = {
        "node_candidate_id": "discipline-context",
        "heading_text": "Điều 31. Kỷ luật sa thải đối với người lao động tự ý bỏ việc",
        "direct_content": "",
    }
    assert (
        close_scope(outbound_title, discipline_text, [discipline_node, discipline_parent], [])[0]
        == "HDLD_LIFECYCLE"
    )


def test_insurance_participant_mentions_do_not_override_health_or_benefit_scope():
    close_scope = domain_scope_module._functional_scope_closure
    health_text = "Đối tượng tham gia bảo hiểm y tế gồm thân nhân của người làm công tác cơ yếu."
    health_node = {"node_candidate_id": "bhyt-participant", "direct_content": health_text}
    assert close_scope("Nghị định về bảo hiểm y tế", health_text, [health_node], [])[0] == (
        "OUT_OF_SCOPE"
    )

    clinical_text = (
        "Thân nhân của người tham gia bảo hiểm xã hội bị suy giảm sức khỏe, giám định để hưởng "
        "trợ cấp tử tuất hằng tháng."
    )
    clinical_node = {"node_candidate_id": "clinical-recipient", "direct_content": clinical_text}
    clinical_parent = {
        "node_candidate_id": "clinical-assessment",
        "heading_text": "Khám giám định lần đầu để xác định mức suy giảm khả năng lao động",
        "direct_content": "",
    }
    assert (
        close_scope(
            "Thông tư về giám định y khoa", clinical_text, [clinical_node, clinical_parent], []
        )[0]
        == "OUT_OF_SCOPE"
    )

    contribution_text = (
        "Người sử dụng lao động phải đóng bảo hiểm xã hội bắt buộc hằng tháng cho người lao động."
    )
    contribution_node = {
        "node_candidate_id": "employer-contribution",
        "direct_content": contribution_text,
    }
    assert (
        close_scope(
            "Văn bản quy định về bảo hiểm xã hội", contribution_text, [contribution_node], []
        )[0]
        == "BHXH_HDLD"
    )


def _source_function_fact_fixture(tmp_path, function_code="HDLD_EMPLOYMENT_TERMS"):
    artifact_id = "artifact-1"
    artifact_sha = "a" * 64
    source_sha = "b" * 64
    catalog_sha = "c" * 64
    structure_sha = "d" * 64
    parent = {
        "node_candidate_id": "source-parent",
        "document_id": "document-1",
        "artifact_id": artifact_id,
        "source_content_sha256": source_sha,
        "parent_node_candidate_id": None,
        "heading_text": "Điều 4. Quyền và nghĩa vụ trong hợp đồng lao động",
        "direct_content": "",
        "source_locator": "$.elements[0]",
    }
    own = {
        "node_candidate_id": "source-own",
        "document_id": "document-1",
        "artifact_id": artifact_id,
        "source_content_sha256": source_sha,
        "parent_node_candidate_id": "source-parent",
        "heading_text": "Khoản 1",
        "direct_content": "Người sử dụng lao động giao kết hợp đồng lao động bằng văn bản.",
        "source_locator": "$.elements[1]",
    }
    sibling = {
        "node_candidate_id": "source-sibling",
        "document_id": "document-1",
        "artifact_id": artifact_id,
        "source_content_sha256": source_sha,
        "parent_node_candidate_id": "source-parent",
        "heading_text": "Khoản 2",
        "direct_content": "Nội dung khác trong cùng điều.",
        "source_locator": "$.elements[2]",
    }
    provisions = [
        {
            "provision_id": "provision-1",
            "document_id": "document-1",
            "source_node_candidate_id": "source-own",
            "verification_status": "CANDIDATE",
        }
    ]
    versions = [
        {
            "provision_id": "provision-1",
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
            "source_content_verification": {
                "artifact_id": artifact_id,
                "source_content_sha256": source_sha,
                "artifact_sha256": artifact_sha,
                "status": "SOURCE_CONTENT_VERIFIED",
            },
        }
    ]

    def support(role, node, quote_field):
        quote = node[quote_field]
        return {
            "role": role,
            "node_candidate_id": node["node_candidate_id"],
            "quote_field": quote_field,
            "exact_quote": quote,
            "quote_sha256": hashlib.sha256(quote.encode("utf-8")).hexdigest(),
            "source_locator": node["source_locator"],
        }

    facts = [
        {
            "provision_id": "provision-1",
            "source_artifact_id": artifact_id,
            "source_content_sha256": source_sha,
            "function_code": function_code,
            "support_nodes": [
                support("OWN", own, "direct_content"),
                support("ANCESTOR", parent, "heading_text"),
            ],
        }
    ]
    path = tmp_path / "source-function-facts.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": "domain_scope_source_function_facts_v1",
                "catalog_sha256": catalog_sha,
                "structure_output_sha256": structure_sha,
                "facts": facts,
            }
        ),
        encoding="utf-8",
    )
    verified_artifacts_by_id = {
        artifact_id: {
            "artifact_id": artifact_id,
            "artifact_key": "artifact-key",
            "source_id": "source-1",
            "document_key": "Document 1",
            "catalog_stage": "EXPANDED",
            "selection_verification_status": "VERIFIED",
            "sha256": artifact_sha,
            "quality_status": "PASSED",
            "validation": {"status": "PASSED"},
        }
    }
    return (
        path,
        verified_artifacts_by_id,
        catalog_sha,
        structure_sha,
        provisions,
        versions,
        {"document-1": [own, parent, sibling]},
    )


def test_verified_source_function_facts_use_closed_function_mapping(tmp_path):
    loader = domain_scope_module._verified_source_function_facts
    for function_code, expected in (
        ("HDLD_EMPLOYMENT_TERMS", "HDLD_LIFECYCLE"),
        ("OUT_INSURANCE_BENEFIT_REGIME", "OUT_OF_SCOPE"),
    ):
        args = _source_function_fact_fixture(tmp_path, function_code)
        path, verified_artifacts_by_id, catalog_sha, structure_sha, provisions, versions, nodes = (
            args
        )
        resolved, digest = loader(
            path,
            verified_artifacts_by_id=verified_artifacts_by_id,
            catalog_sha256=catalog_sha,
            structure_sha256=structure_sha,
            provisions=provisions,
            versions=versions,
            blocked_provision_ids=set(),
            structure_nodes_by_document=nodes,
        )
        assert resolved["provision-1"]["domain_decision"] == expected
        assert resolved["provision-1"]["context_node_id"] == "source-parent"
        assert digest == hashlib.sha256(path.read_bytes()).hexdigest()


def test_verified_source_function_facts_accepts_matching_composed_version(tmp_path):
    args = _source_function_fact_fixture(tmp_path)
    path, verified_artifacts_by_id, catalog_sha, structure_sha, provisions, versions, nodes = args
    versions[0]["version_kind"] = "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"

    resolved, _ = domain_scope_module._verified_source_function_facts(
        path,
        verified_artifacts_by_id=verified_artifacts_by_id,
        catalog_sha256=catalog_sha,
        structure_sha256=structure_sha,
        provisions=provisions,
        versions=versions,
        blocked_provision_ids=set(),
        structure_nodes_by_document=nodes,
    )

    assert resolved["provision-1"]["domain_decision"] == "HDLD_LIFECYCLE"


def test_verified_source_function_facts_allows_target_without_reconstructed_version(tmp_path):
    args = _source_function_fact_fixture(tmp_path)
    path, verified_artifacts_by_id, catalog_sha, structure_sha, provisions, versions, nodes = args
    versions.clear()

    resolved, _ = domain_scope_module._verified_source_function_facts(
        path,
        verified_artifacts_by_id=verified_artifacts_by_id,
        catalog_sha256=catalog_sha,
        structure_sha256=structure_sha,
        provisions=provisions,
        versions=versions,
        blocked_provision_ids=set(),
        structure_nodes_by_document=nodes,
    )

    assert resolved["provision-1"]["domain_decision"] == "HDLD_LIFECYCLE"


@pytest.mark.parametrize(
    ("mismatch", "error_type", "message"),
    [
        ("artifact_id", ValueError, "crosses reconstructed source versions"),
        ("source_content_sha256", ValueError, "crosses reconstructed source versions"),
        ("missing_proof", TypeError, "without source content proof"),
    ],
)
def test_verified_source_function_facts_rejects_other_source_version_proof(
    tmp_path, mismatch, error_type, message
):
    args = _source_function_fact_fixture(tmp_path)
    path, verified_artifacts_by_id, catalog_sha, structure_sha, provisions, versions, nodes = args
    other_version = dict(versions[0])
    other_version["version_id"] = "version-from-another-source"
    proof = dict(other_version["source_content_verification"])
    if mismatch == "missing_proof":
        other_version.pop("source_content_verification")
    else:
        proof[mismatch] = "different-source"
        other_version["source_content_verification"] = proof
    versions.append(other_version)

    with pytest.raises(error_type, match=message):
        domain_scope_module._verified_source_function_facts(
            path,
            verified_artifacts_by_id=verified_artifacts_by_id,
            catalog_sha256=catalog_sha,
            structure_sha256=structure_sha,
            provisions=provisions,
            versions=versions,
            blocked_provision_ids=set(),
            structure_nodes_by_document=nodes,
        )


def test_verified_source_function_facts_reject_bad_source_support(tmp_path):
    loader = domain_scope_module._verified_source_function_facts

    def load_fixture(args):
        path, verified_artifacts_by_id, catalog_sha, structure_sha, provisions, versions, nodes = (
            args
        )
        return loader(
            path,
            verified_artifacts_by_id=verified_artifacts_by_id,
            catalog_sha256=catalog_sha,
            structure_sha256=structure_sha,
            provisions=provisions,
            versions=versions,
            blocked_provision_ids=set(),
            structure_nodes_by_document=nodes,
        )

    args = _source_function_fact_fixture(tmp_path)
    path = args[0]
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["facts"][0]["support_nodes"][0]["quote_sha256"] = "0" * 64
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="quote checksum"):
        load_fixture(args)

    args = _source_function_fact_fixture(tmp_path)
    path = args[0]
    payload = json.loads(path.read_text(encoding="utf-8"))
    support = payload["facts"][0]["support_nodes"][1]
    support["node_candidate_id"] = "source-sibling"
    support["exact_quote"] = args[-1]["document-1"][2]["heading_text"]
    support["quote_sha256"] = hashlib.sha256(support["exact_quote"].encode()).hexdigest()
    support["source_locator"] = args[-1]["document-1"][2]["source_locator"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="outside target tree"):
        load_fixture(args)


@pytest.mark.parametrize("blocked_status", ["UNKNOWN", "CONFLICT"])
def test_verified_source_function_facts_never_promote_blocked_rows(tmp_path, blocked_status):
    args = _source_function_fact_fixture(tmp_path)
    path, verified_artifacts_by_id, catalog_sha, structure_sha, provisions, versions, nodes = args
    provisions[0]["verification_status"] = blocked_status
    with pytest.raises(ValueError, match="UNKNOWN or CONFLICT"):
        domain_scope_module._verified_source_function_facts(
            path,
            verified_artifacts_by_id=verified_artifacts_by_id,
            catalog_sha256=catalog_sha,
            structure_sha256=structure_sha,
            provisions=provisions,
            versions=versions,
            blocked_provision_ids={"provision-1"},
            structure_nodes_by_document=nodes,
        )


def test_verified_source_function_facts_reject_unknown_code_extra_fields_and_stale_proof(
    tmp_path,
):
    loader = domain_scope_module._verified_source_function_facts

    def load_fixture(args):
        path, verified_artifacts_by_id, catalog_sha, structure_sha, provisions, versions, nodes = (
            args
        )
        return loader(
            path,
            verified_artifacts_by_id=verified_artifacts_by_id,
            catalog_sha256=catalog_sha,
            structure_sha256=structure_sha,
            provisions=provisions,
            versions=versions,
            blocked_provision_ids=set(),
            structure_nodes_by_document=nodes,
        )

    args = _source_function_fact_fixture(tmp_path)
    payload = json.loads(args[0].read_text(encoding="utf-8"))
    payload["facts"][0]["function_code"] = "UNKNOWN_FUNCTION"
    args[0].write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported source-function code"):
        load_fixture(args)

    args = _source_function_fact_fixture(tmp_path)
    payload = json.loads(args[0].read_text(encoding="utf-8"))
    payload["facts"].append(payload["facts"][0])
    args[0].write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate source-function fact"):
        load_fixture(args)

    args = _source_function_fact_fixture(tmp_path)
    payload = json.loads(args[0].read_text(encoding="utf-8"))
    payload["facts"][0]["decision"] = "HDLD_LIFECYCLE"
    args[0].write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported fields"):
        load_fixture(args)

    args = _source_function_fact_fixture(tmp_path)
    args[5][0]["source_content_verification"]["artifact_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="unverified source content"):
        load_fixture(args)

    args = _source_function_fact_fixture(tmp_path)
    payload = json.loads(args[0].read_text(encoding="utf-8"))
    payload["structure_output_sha256"] = "e" * 64
    args[0].write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="not bound to the active catalog and structure"):
        load_fixture(args)


def _source_manifest_fixture(tmp_path):
    catalog_sha = "c" * 64
    raw_sha = "a" * 64
    catalog = {
        "snapshot_cutoff": "2026-09-04",
        "artifacts": [
            {
                "artifact_key": "artifact-key",
                "source_id": "source-1",
                "document_key": "Document 1",
                "catalog_stage": "EXPANDED",
                "selection_verification_status": "VERIFIED",
            }
        ],
    }
    manifest_path = tmp_path / "official_sources.json"
    manifest = {
        "schema_version": 3,
        "snapshot_cutoff": "2026-09-04",
        "status": "SUCCEEDED",
        "active_catalog_sha256": catalog_sha,
        "catalog_sha256": catalog_sha,
        "artifacts": [
            {
                "artifact_id": "artifact-1",
                "artifact_key": "artifact-key",
                "source_id": "source-1",
                "document_key": "Document 1",
                "catalog_stage": "EXPANDED",
                "selection_verification_status": "VERIFIED",
                "sha256": raw_sha,
                "quality_status": "PASSED",
                "validation": {"status": "PASSED"},
            }
        ],
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    structure_run = {
        "manifest_path": manifest_path.as_posix(),
        "manifest_sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    }
    return manifest_path, structure_run, catalog, catalog_sha


def test_verified_source_manifest_maps_only_active_verified_artifacts(tmp_path):
    path, structure_run, catalog, catalog_sha = _source_manifest_fixture(tmp_path)
    artifacts, digest = domain_scope_module._verified_source_manifest_artifacts(
        path,
        structure_run=structure_run,
        catalog=catalog,
        catalog_sha256=catalog_sha,
    )
    assert set(artifacts) == {"artifact-1"}
    assert artifacts["artifact-1"]["sha256"] == "a" * 64
    assert digest == structure_run["manifest_sha256"]


def test_verified_source_manifest_accepts_identical_content_from_another_path(tmp_path):
    path, structure_run, catalog, catalog_sha = _source_manifest_fixture(tmp_path)
    structure_run["manifest_path"] = "data/manifests/expand/official_sources.json"
    copied_path = tmp_path / "different-working-directory" / "official_sources.json"
    copied_path.parent.mkdir()
    copied_path.write_bytes(path.read_bytes())

    artifacts, digest = domain_scope_module._verified_source_manifest_artifacts(
        copied_path,
        structure_run=structure_run,
        catalog=catalog,
        catalog_sha256=catalog_sha,
    )

    assert set(artifacts) == {"artifact-1"}
    assert digest == structure_run["manifest_sha256"]


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda row: row.update(selection_verification_status="CANDIDATE"), "not verified"),
        (lambda row: row.update(sha256="bad-hash"), "not verified"),
    ],
)
def test_verified_source_manifest_rejects_unverified_or_malformed_artifact(
    tmp_path, mutate, message
):
    path, structure_run, catalog, catalog_sha = _source_manifest_fixture(tmp_path)
    manifest = json.loads(path.read_text(encoding="utf-8"))
    mutate(manifest["artifacts"][0])
    path.write_text(json.dumps(manifest), encoding="utf-8")
    structure_run["manifest_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match=message):
        domain_scope_module._verified_source_manifest_artifacts(
            path,
            structure_run=structure_run,
            catalog=catalog,
            catalog_sha256=catalog_sha,
        )


def test_verified_source_manifest_requires_structure_bound_sha_and_active_catalog(tmp_path):
    path, structure_run, catalog, catalog_sha = _source_manifest_fixture(tmp_path)
    structure_run["manifest_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="not bound to the verified structure run"):
        domain_scope_module._verified_source_manifest_artifacts(
            path,
            structure_run=structure_run,
            catalog=catalog,
            catalog_sha256=catalog_sha,
        )

    path, structure_run, catalog, catalog_sha = _source_manifest_fixture(tmp_path)
    catalog["snapshot_cutoff"] = "2025-01-01"
    with pytest.raises(ValueError, match="not bound to the active catalog and snapshot"):
        domain_scope_module._verified_source_manifest_artifacts(
            path,
            structure_run=structure_run,
            catalog=catalog,
            catalog_sha256=catalog_sha,
        )
