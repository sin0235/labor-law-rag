import json

import pytest

from labor_law_rag.temporal.domain_boundary import (
    _document_expiry_decision,
    _load_end_bound_decisions,
    _load_unresolved_end_bound_reviews,
    _official_source_url,
    _partial_expiry_review_context,
    _require_disjoint,
    _require_exact,
    _reviewed_end_bound,
    _temporal_status,
    _unique_index,
    _validate_action,
    _version_has_direct_source,
)


def test_official_source_url_is_locked_to_catalog_record():
    catalog = {
        "artifacts": [
            {
                "artifact_key": "vbpl-123-record",
                "url": "https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/123",
            }
        ]
    }
    document = {"source": "vbpl", "external_id": "123"}

    assert _official_source_url(catalog, document).endswith("/123")
    with pytest.raises(ValueError, match="not unique"):
        _official_source_url(catalog, document | {"external_id": "missing"})


@pytest.mark.parametrize("schema_version", [2, 3])
def test_unresolved_end_bound_reviews_are_snapshot_locked_and_non_normative(
    tmp_path, schema_version
):
    path = tmp_path / "end-bounds.json"
    review = {
        "review_id": "review-1",
        "decision_status": "REVIEWED_NO_DIRECT_END_BOUND_FOUND",
        "version_id": "version-1",
        "target_document_id": "document-1",
        "target_version_content_hash": "version-sha",
        "review_reason": "CURRENT_NO_LATER_END_ASSERTION",
        "reviewed_artifact_id": "artifact-1",
        "reviewed_content_sha256": "content-sha",
        "official_source_url": ("https://vbpl-bientap-gateway.moj.gov.vn/api/qtdc/public/doc/1"),
        "review_basis": "Không có căn cứ trực tiếp để đóng biên trong nguồn đã khóa.",
        "reviewed_at": "2026-08-09",
    }
    root = {
        "schema_version": schema_version,
        "snapshot_cutoff": "2026-08-04",
        "catalog_sha256": "catalog-sha",
        "normative_gold_eligible": False,
        "decisions": [],
        "unresolved_reviews": [review],
    }
    path.write_text(json.dumps(root), encoding="utf-8")

    assert _load_end_bound_decisions(path, "catalog-sha", "2026-08-04") == {}
    assert _load_unresolved_end_bound_reviews(path, "catalog-sha", "2026-08-04") == {
        "version-1": review
    }
    path.write_text(json.dumps(root | {"catalog_sha256": "stale"}), encoding="utf-8")
    with pytest.raises(ValueError, match="do not match"):
        _load_unresolved_end_bound_reviews(path, "catalog-sha", "2026-08-04")


def test_domain_boundary_materialization_fails_closed():
    action = {
        "action_id": "action-1",
        "action_type": "AMEND",
        "creates_version_id": "version-2",
        "ends_version_id": "version-1",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_graph_eligible": True,
        "normative_gold_eligible": False,
        "effective_date": "2025-01-01",
        "effective_date_bound_state": "KNOWN",
        "artifact_id": "artifact-1",
        "artifact_locator": "$.data[0]",
    }
    _validate_action(action)
    assert _version_has_direct_source(
        {
            "evidence": [
                {
                    "artifact_id": "artifact-1",
                    "artifact_locator": "$.data[0]",
                    "source_content_sha256": "sha256",
                }
            ]
        }
    )
    assert not _version_has_direct_source({"evidence": []})
    assert _temporal_status(
        {
            "valid_from": "2024-01-01",
            "valid_to": "2025-01-01",
            "start_bound_state": "KNOWN",
            "end_bound_state": "KNOWN",
            "verification_status": "VERIFIED_BOUNDED",
        }
    ) == ("VERIFIED_BOUNDED", True)
    assert _temporal_status(
        {
            "valid_from": "2025-01-01",
            "valid_to": None,
            "start_bound_state": "KNOWN",
            "end_bound_state": "UNKNOWN",
            "verification_status": "VERIFIED_START_END_UNKNOWN",
        }
    ) == ("UNKNOWN_END_BOUND", False)

    with pytest.raises(ValueError, match="missing or duplicate"):
        _unique_index([{"id": "same"}, {"id": "same"}], "id", "rows")
    with pytest.raises(ValueError, match="not closed"):
        _require_exact({"a"}, {"a", "orphan"}, "references")
    with pytest.raises(ValueError, match="overlaps"):
        _require_disjoint({"duplicate"}, {"duplicate"}, "overlay")
    with pytest.raises(ValueError, match="unsafe start"):
        _temporal_status(
            {
                "valid_from": None,
                "valid_to": None,
                "start_bound_state": "UNKNOWN",
                "end_bound_state": "UNKNOWN",
                "verification_status": "UNKNOWN",
            }
        )
    with pytest.raises(ValueError, match="not safe"):
        _validate_action(action | {"effective_date_bound_state": "UNKNOWN"})


def test_document_expiry_requires_matching_official_assertions():
    document = {
        "document_id": "document-1",
        "document_candidate_id": "vbpl:1",
        "artifact_id": "artifact-1",
        "effectivity_status_raw": "Hết hiệu lực toàn bộ",
        "effective_to": "2026-03-01",
    }
    assertions = [
        {
            "assertion_id": "status-1",
            "subject_id": "vbpl:1",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.data.effStatus.name",
            "field": "effectivity_status",
            "normalized_value": "Hết hiệu lực toàn bộ",
        },
        {
            "assertion_id": "date-1",
            "subject_id": "vbpl:1",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.data.effTo",
            "field": "effective_to",
            "normalized_value": "2026-03-01",
        },
    ]

    bound, reason = _document_expiry_decision(document, assertions, "2025-01-01")

    assert reason is None
    assert bound["valid_to"] == "2026-03-01"
    assert bound["end_bound_artifact_locator"] == "$.data.effTo"
    assert bound["verification_status"] == "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY"
    assert _document_expiry_decision(
        document
        | {
            "effectivity_status_raw": "Hết hiệu lực một phần",
            "effective_to": None,
        },
        [assertions[0] | {"normalized_value": "Hết hiệu lực một phần"}],
        "2025-01-01",
    ) == (None, "PARTIAL_EXPIRY_REQUIRES_PROVISION_ACTION")
    assert _document_expiry_decision(document, assertions, "2027-01-01") == (
        None,
        "DOCUMENT_EXPIRY_DATE_NOT_AFTER_VERSION_START",
    )


def test_partial_expiry_context_only_reports_later_non_creator_actions():
    creator = {
        "source_action_candidate_id": "creator",
        "target_entity_id": "target-document",
    }
    candidates = [
        {
            "source_action_candidate_id": "creator",
            "asserting_document_id": "creator-document",
            "target_document_id": "target-document",
            "resolution_status": "EXACT_UNIQUE",
        },
        {
            "source_action_candidate_id": "later",
            "asserting_document_id": "later-document",
            "target_document_id": "target-document",
            "resolution_status": "NO_STRUCTURE_MATCH",
        },
    ]
    documents = {
        "creator-document": {"effective_from": "2025-03-23"},
        "later-document": {"effective_from": "2025-08-07"},
    }

    context = _partial_expiry_review_context(
        {"valid_from": "2025-03-23"},
        creator,
        candidates,
        documents,
    )

    assert context == {
        "review_reason": "PARTIAL_EXPIRY_LATER_ACTION_MAPPING_UNRESOLVED",
        "candidate_action_ids": ["later"],
        "candidate_resolution_statuses": ["NO_STRUCTURE_MATCH"],
    }
    candidates[1]["resolution_status"] = "EXACT_UNIQUE"
    assert (
        _partial_expiry_review_context(
            {"valid_from": "2025-03-23"}, creator, candidates, documents
        )["review_reason"]
        == "PARTIAL_EXPIRY_LATER_ACTION_TRANSITION_UNRESOLVED"
    )
    assert (
        _partial_expiry_review_context(
            {"valid_from": "2025-03-23"},
            creator,
            candidates[:1],
            documents,
        )["review_reason"]
        == "PARTIAL_EXPIRY_NO_MAPPED_LATER_PROVISION_ACTION"
    )


def test_reviewed_end_bound_is_locked_to_source_node_and_effective_date_assertion():
    decision = {
        "decision_id": "decision-1",
        "version_id": "version-1",
        "target_document_id": "target-document",
        "source_document_id": "source-document",
        "source_document_number": "22/2019/TT-NHNN",
        "relation_type": "CEASES_EFFECT_FOR_PROVISION_SCOPE",
        "valid_to": "2020-01-01",
        "target_version_content_hash": "version-sha",
        "source_scope_text": "đối với ngân hàng",
        "target_scope_text": "Ngân hàng thương mại",
        "source_node_candidate_id": "node-1",
        "source_artifact_id": "artifact-1",
        "source_artifact_locator": "$.data.content[1]",
        "source_content_sha256": "content-sha",
        "source_direct_content_sha256": "direct-sha",
        "effective_from_assertion_id": "assertion-1",
        "effective_from_artifact_locator": "$.data.effFrom",
    }
    bound = _reviewed_end_bound(
        decision,
        {"valid_from": "2016-01-01"},
        {
            "version_id": "version-1",
            "content_hash": "version-sha",
            "text_normalized": "Ngân hàng thương mại không được cấp tín dụng.",
        },
        {
            "action-1": {
                "creates_version_id": "version-1",
                "target_entity_id": "target-document",
            }
        },
        {
            "target-document": {
                "number_normalized": "36/2014/TT-NHNN",
                "effectivity_status_raw": "Hết hiệu lực toàn bộ",
                "effective_to": None,
            },
            "source-document": {
                "number_normalized": "22/2019/TT-NHNN",
                "document_candidate_id": "vbpl:1",
                "artifact_id": "artifact-1",
            },
        },
        {
            "node-1": {
                "document_id": "source-document",
                "artifact_id": "artifact-1",
                "source_locator": "$.data.content[1]",
                "source_content_sha256": "content-sha",
                "direct_content": ("Thông tư số 36/2014/TT-NHNN hết hiệu lực đối với ngân hàng."),
                "direct_content_sha256": "direct-sha",
            }
        },
        {
            "assertion-1": {
                "subject_id": "vbpl:1",
                "artifact_id": "artifact-1",
                "artifact_locator": "$.data.effFrom",
                "field": "effective_from",
                "normalized_value": "2020-01-01",
            }
        },
    )

    assert bound["valid_to"] == "2020-01-01"
    assert bound["verification_status"] == "VERIFIED_BOUNDED_REVIEWED_SOURCE_REPLACEMENT"
    with pytest.raises(ValueError, match="disagrees"):
        _reviewed_end_bound(
            decision | {"valid_to": "2020-01-02"},
            {"valid_from": "2016-01-01"},
            {"version_id": "version-1"},
            {},
            {},
            {},
            {},
        )
