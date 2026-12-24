import hashlib
import inspect
import json

import pytest

from labor_law_rag.temporal.domain_boundary import (
    _canonical_document_index,
    _direct_document_cessation,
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
    materialize_domain_boundary,
)
from tests.integration.catalog_fixture import catalog_v2


def test_domain_boundary_accepts_shared_review_resolution_path():
    assert "review_resolution_path" in inspect.signature(materialize_domain_boundary).parameters


def test_exact_source_action_closes_old_version_without_certifying_successor():
    version = {
        "version_id": "old",
        "provision_id": "clause",
        "content_hash": "hash",
        "text_normalized": "Nội dung cũ.",
    }
    decision = {
        "decision_id": "end",
        "target_document_id": "target",
        "source_document_id": "source",
        "source_document_number": "110/2002/NĐ-CP",
        "relation_type": "CEASES_EFFECT_FOR_PROVISION_SCOPE",
        "valid_to": "2003-01-01",
        "target_version_content_hash": "hash",
        "source_node_candidate_id": "node",
        "source_artifact_id": "artifact",
        "source_artifact_locator": "locator",
        "source_content_sha256": "sha",
        "source_direct_content_sha256": "direct",
        "source_scope_text": "khoản 2 Điều 3",
        "target_scope_text": "Nội dung cũ.",
        "effective_from_assertion_id": "date",
        "effective_from_artifact_locator": "$.data.effFrom",
        "ending_source_action_id": "ending",
        "ending_source_action_candidate_id": "candidate",
    }
    ending = {
        "action_id": "ending",
        "source_action_candidate_id": "candidate",
        "target_entity_id": "target",
        "verification_status": "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED",
        "action_type": "AMEND",
        "effective_date_bound_state": "KNOWN",
        "effective_date": "2003-01-01",
        "artifact_id": "artifact",
        "artifact_locator": "locator",
        "creates_version_id": None,
    }
    creator = {"creates_version_id": "old", "target_entity_id": "target"}
    documents = {
        "target": {"effective_to": "2013-07-01", "effectivity_status_raw": "Hết hiệu lực toàn bộ"},
        "source": {
            "document_candidate_id": "source-candidate",
            "number_normalized": "110/2002/NĐ-CP",
            "artifact_id": "artifact",
        },
    }
    nodes = {
        "node": {
            "document_id": "source",
            "artifact_id": "artifact",
            "source_locator": "locator",
            "source_content_sha256": "sha",
            "direct_content_sha256": "direct",
            "direct_content": "Sửa đổi khoản 2 Điều 3 như sau:",
        }
    }
    assertions = {
        "date": {
            "subject_id": "source-candidate",
            "artifact_id": "artifact",
            "artifact_locator": "$.data.effFrom",
            "field": "effective_from",
            "normalized_value": "2003-01-01",
        }
    }
    mapping = {
        "source_action_candidate_id": "candidate",
        "target_document_id": "target",
        "action_type": "AMEND",
        "resolution_status": "EXACT_UNIQUE",
        "reference_scope_complete": True,
        "candidate_provision_ids": ["clause"],
        "artifact_id": "artifact",
        "artifact_locator": "locator",
    }
    bound = _reviewed_end_bound(
        decision,
        {"valid_from": "1999-11-24"},
        version,
        [creator, ending],
        documents,
        nodes,
        assertions,
        [mapping],
    )
    assert bound["valid_to"] == "2003-01-01" and ending["creates_version_id"] is None
    for changed in (
        {"candidate_provision_ids": ["other"]},
        {"resolution_status": "PARTIAL_EXACT_MATCH"},
        {"reference_scope_complete": False},
    ):
        with pytest.raises(ValueError, match="exact target"):
            _reviewed_end_bound(
                decision,
                {"valid_from": "1999-11-24"},
                version,
                [creator, ending],
                documents,
                nodes,
                assertions,
                [mapping | changed],
            )


def test_canonical_document_index_collapses_identity_duplicates():
    rows = [
        {"document_id": "document-1", "is_canonical": False},
        {"document_id": "document-1", "is_canonical": True},
    ]
    assert _canonical_document_index(rows, "documents")["document-1"]["is_canonical"] is True
    with pytest.raises(ValueError, match="duplicate canonical"):
        _canonical_document_index(
            [{"document_id": "document-1", "is_canonical": True}] * 2,
            "documents",
        )


def _write_empty_stage(directory, names, catalog_sha256, inputs=None):
    directory.mkdir()
    empty_sha256 = hashlib.sha256(b"").hexdigest()
    for name in names:
        (directory / name).write_text("", encoding="utf-8")
    run = {
        "status": "SUCCEEDED",
        "catalog_sha256": catalog_sha256,
        "output_sha256": {name: empty_sha256 for name in names},
    }
    if inputs is not None:
        run["inputs"] = inputs
    (directory / "run.json").write_text(json.dumps(run), encoding="utf-8")


def test_domain_boundary_materializes_empty_overlay_when_no_relation_path(tmp_path):
    catalog = catalog_v2(
        {
            "schema_version": 1,
            "snapshot_cutoff": "2026-08-04",
            "sources": {
                "vbpl": {
                    "source_url": "https://vbpl.example.test/",
                    "access": "public_ungated",
                    "license": "not_declared",
                    "revision": None,
                    "limitations": ["Test source."],
                    "allowed_hosts": ["vbpl.example.test"],
                }
            },
            "artifacts": [
                {
                    "artifact_key": "vbpl-1",
                    "source": "vbpl",
                    "url": "https://vbpl.example.test/1",
                    "selection_reason": "relation_candidate",
                }
            ],
        }
    )
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    empty_sha256 = hashlib.sha256(b"").hexdigest()
    identity = tmp_path / "identity"
    reconstruction = tmp_path / "reconstruction"
    promotion = tmp_path / "promotion"
    domain_scope = tmp_path / "domain_scope"
    domain_relations = tmp_path / "domain_relations"
    _write_empty_stage(identity, ["documents.jsonl"], catalog_sha256)
    _write_empty_stage(
        reconstruction,
        ["provision_identities.jsonl", "provision_versions.jsonl"],
        catalog_sha256,
    )
    _write_empty_stage(
        promotion,
        [
            "normative_legislative_actions.jsonl",
            "normative_provision_versions.jsonl",
            "normative_effectivity_intervals.jsonl",
        ],
        catalog_sha256,
    )
    _write_empty_stage(
        domain_scope,
        [
            "promoted_transition_domain_decisions.jsonl",
            "domain_documents.jsonl",
            "provision_domain_decisions.jsonl",
            "domain_normative_provision_versions.jsonl",
            "domain_normative_effectivity_intervals.jsonl",
            "domain_normative_legislative_actions.jsonl",
            "verified_action_domain_decisions.jsonl",
        ],
        catalog_sha256,
    )
    _write_empty_stage(
        domain_relations,
        [
            "domain_relation_decisions.jsonl",
            "source_verified_domain_relations.jsonl",
            "priority_relation_review_queue.jsonl",
            "deferred_transition_relation_decisions.jsonl",
        ],
        catalog_sha256,
        {
            "identity_documents.jsonl": empty_sha256,
            "reconstruction_provision_identities.jsonl": empty_sha256,
            "reconstruction_provision_versions.jsonl": empty_sha256,
            "promotion_normative_legislative_actions.jsonl": empty_sha256,
            "domain_documents.jsonl": empty_sha256,
            "promoted_transition_domain_decisions.jsonl": empty_sha256,
            "domain_normative_legislative_actions.jsonl": empty_sha256,
        },
    )

    run = materialize_domain_boundary(
        catalog_path,
        identity,
        reconstruction,
        promotion,
        domain_scope,
        domain_relations,
        tmp_path / "domain_boundary",
    )

    assert run["status"] == "SUCCEEDED"
    assert run["counts"]["boundary_transition_domain_decisions"] == 0
    assert (
        tmp_path / "domain_boundary" / "boundary_transition_domain_decisions.jsonl"
    ).read_text() == ""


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
        "effective_date": "2025-01-01",
        "effective_date_bound_state": "KNOWN",
        "artifact_id": "artifact-1",
        "artifact_locator": "$.data[0]",
    }
    _validate_action(action)
    _validate_action(action | {"action_type": "ADD", "ends_version_id": None})
    with pytest.raises(ValueError, match="not safe"):
        _validate_action(action | {"action_type": "ADD"})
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
    assert _temporal_status(
        {
            "valid_from": "2025-01-01",
            "valid_to": None,
            "start_bound_state": "KNOWN",
            "end_bound_state": "OPEN_ENDED_VERIFIED",
            "verification_status": "OPEN_ENDED_VERIFIED",
        }
    ) == ("OPEN_ENDED_VERIFIED", True)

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


@pytest.mark.parametrize("creates", [None, "new"])
def test_domain_boundary_accepts_verified_replace_endpoints(creates):
    action = {
        "action_id": "replace",
        "action_type": "REPLACE",
        "creates_version_id": creates,
        "ends_version_id": "old",
        "verification_status": "VERIFIED_LEGISLATIVE_TRANSITION",
        "normative_graph_eligible": True,
        "effective_date": "2020-01-01",
        "effective_date_bound_state": "KNOWN",
        "artifact_id": "source",
        "artifact_locator": "$.data[0]",
    }
    _validate_action(action)
    for changed in [
        {"ends_version_id": None},
        {"effective_date_bound_state": "UNKNOWN"},
        {"verification_status": "UNKNOWN"},
    ]:
        with pytest.raises(ValueError, match="not safe"):
            _validate_action(action | changed)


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
    assert bound is not None
    assert bound["valid_to"] == "2026-03-01"
    assert bound["end_bound_artifact_locator"] == "$.data.effTo"
    assert bound["verification_status"] == "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY"
    assert _document_expiry_decision(
        document, assertions, "2025-01-01", unresolved_event_dates=("2025-06-01",)
    ) == (None, "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED")
    assert _document_expiry_decision(
        document, assertions, "2025-01-01", unresolved_event_dates=(None,)
    ) == (None, "UPSTREAM_TRANSITION_CHAIN_UNRESOLVED")
    assert (
        _document_expiry_decision(
            document, assertions, "2025-01-01", unresolved_event_dates=("2024-01-01", "2026-03-01")
        )[0]
        == bound
    )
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


def test_current_document_metadata_does_not_certify_provision_closure():
    document = {
        "document_id": "document-current",
        "document_candidate_id": "vbpl:current",
        "artifact_id": "artifact-current",
        "effectivity_status_raw": "Còn hiệu lực",
        "effective_to": None,
    }
    bound, reason = _document_expiry_decision(
        document,
        [
            {
                "assertion_id": "status-current",
                "subject_id": "vbpl:current",
                "artifact_id": "artifact-current",
                "artifact_locator": "$.data.effStatus.name",
                "field": "effectivity_status",
                "normalized_value": "Còn hiệu lực",
            }
        ],
        "2025-01-01",
        "2026-09-04",
    )

    assert bound is None
    assert reason == "PROVISION_CLOSURE_NOT_CERTIFIED_BY_DOCUMENT_STATUS"


def test_current_document_metadata_accepts_future_effective_to():
    document = {
        "document_id": "document-current-future",
        "document_candidate_id": "vbpl:current-future",
        "artifact_id": "artifact-current-future",
        "effectivity_status_raw": "Còn hiệu lực",
        "effective_to": "2026-09-10",
    }
    assertions = [
        {
            "assertion_id": "status-current-future",
            "subject_id": "vbpl:current-future",
            "artifact_id": "artifact-current-future",
            "artifact_locator": "$.data.effStatus.name",
            "field": "effectivity_status",
            "normalized_value": "Còn hiệu lực",
        },
        {
            "assertion_id": "date-current-future",
            "subject_id": "vbpl:current-future",
            "artifact_id": "artifact-current-future",
            "artifact_locator": "$.data.effTo",
            "field": "effective_to",
            "normalized_value": "2026-09-10",
        },
    ]

    bound, reason = _document_expiry_decision(document, assertions, "2022-01-01", "2026-09-04")

    assert reason is None
    assert bound is not None
    assert bound["valid_to"] == "2026-09-10"
    assert bound["verification_status"] == "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY"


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


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "2: Nghị định số 95/2013/NĐ-CP hết hiệu lực thi hành kể từ ngày Nghị định này có hiệu lực.",
            True,
        ),
        (
            "Thông tư hướng dẫn Nghị định số 95/2013/NĐ-CP hết hiệu lực kể từ ngày Thông tư này có hiệu lực.",
            False,
        ),
        (
            "Điều 5 Nghị định số 95/2013/NĐ-CP hết hiệu lực kể từ ngày Nghị định này có hiệu lực.",
            False,
        ),
        ("Nghị định số 95/2013/NĐ-CP hết hiệu lực từ ngày 01/01/2020.", False),
        (
            "Nghị định số 95/2013/NĐ-CP hết hiệu lực kể từ ngày Nghị định này có hiệu lực, trừ Điều 5.",
            False,
        ),
        (
            "Nghị định số 95/2013/NĐ-CP không hết hiệu lực kể từ ngày Nghị định này có hiệu lực.",
            False,
        ),
    ],
)
def test_document_cessation_binds_whole_target_and_source_start(text, expected):
    assert _direct_document_cessation(text, "95/2013/NĐ-CP") is expected


def test_raw_document_cessation_checks_inherited_subject_date_and_checksums(tmp_path):
    import hashlib

    from labor_law_rag.cross_document.domain_relations import _elements_and_preamble
    from labor_law_rag.temporal.domain_boundary import _raw_document_cessation

    content = (
        "<p>2. Kể từ ngày Nghị định này có hiệu lực thi hành, các Nghị định sau đây hết hiệu lực thi hành:</p>"
        "<p>a) Nghị định số 44/2013/NĐ-CP về hợp đồng lao động; "
        "Nghị định số 05/2015/NĐ-CP quy định về lao động;</p>"
    )
    path = tmp_path / "raw.json"
    path.write_text(
        json.dumps(
            {
                "data": {
                    "id": 1,
                    "effFrom": "2021-02-01T00:00:00",
                    "documentContent": {"content": content},
                }
            }
        )
    )
    elements = _elements_and_preamble(content)[0]
    sha = lambda text: hashlib.sha256(text.encode()).hexdigest()
    record = {
        "artifact_id": "artifact",
        "storage_path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    documents = {
        "source": {
            "document_id": "source",
            "artifact_id": "artifact",
            "external_id": "1",
            "effective_from": "2021-02-01",
        },
        "target": {
            "document_id": "target",
            "number_normalized": "05/2015/NĐ-CP",
            "effectivity_status_raw": "Hết hiệu lực một phần",
        },
    }
    decision = {
        "decision_id": "decision",
        "version_id": "version",
        "relation_type": "CEASES_EFFECT_FOR_DOCUMENT",
        "source_document_id": "source",
        "target_document_id": "target",
        "valid_to": "2021-02-01",
        "target_version_content_hash": "hash",
        "source_artifact_id": "artifact",
        "source_artifact_sha256": record["sha256"],
        "source_artifact_locator": f"$.data.documentContent.content.html_elements[{elements[1]['index']}]",
        "source_span_sha256": sha(elements[1]["text"]),
        "source_parent_locator": f"$.data.documentContent.content.html_elements[{elements[0]['index']}]",
        "source_parent_sha256": sha(elements[0]["text"]),
    }
    version = {"version_id": "version", "content_hash": "hash"}
    actions = [{"creates_version_id": "version", "target_entity_id": "target"}]
    records = {"artifact": record}
    interval = {"valid_from": "2018-12-15"}
    bound = _raw_document_cessation(decision, interval, version, actions, documents, records)
    assert bound["valid_to"] == "2021-02-01" and bound["end_bound_state"] == "KNOWN"
    assert bound["end_bound_target_status_at_review"] == "Hết hiệu lực một phần"
    for changed in (
        {"valid_to": "2021-02-02"},
        {"source_span_sha256": "stale"},
        {"source_parent_sha256": "stale"},
    ):
        with pytest.raises(ValueError):
            _raw_document_cessation(
                decision | changed, interval, version, actions, documents, records
            )
    nested = documents | {"target": documents["target"] | {"number_normalized": "99/2000/NĐ-CP"}}
    with pytest.raises(ValueError, match="chủ thể"):
        _raw_document_cessation(decision, interval, version, actions, nested, records)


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
                "direct_content": "Thông tư số 36/2014/TT-NHNN hết hiệu lực đối với ngân hàng.",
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
