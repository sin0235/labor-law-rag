import hashlib
import inspect
import json
from collections import Counter
from io import StringIO

import pytest

from labor_law_rag.temporal.reconstruct import (
    ReconstructionError,
    _labelled_content,
    _load_action_coverage,
    _metadata_effectivity,
    _official_status_assertion,
    _ordinary_metadata_blocked,
    _structure_artifact_hashes,
    _summarize_effectivity,
    _write_structure_snapshot,
    reconstruct,
)


def test_reconstruction_accepts_review_resolution_path():
    assert "review_resolution_path" in inspect.signature(reconstruct).parameters


_OUTPUT_NAMES = (
    "provision_identities.jsonl",
    "provision_versions.jsonl",
    "effectivity_intervals.jsonl",
)
_COMPOSED = "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"


def _node(
    node_candidate_id,
    node_type,
    *,
    parent=None,
    label=None,
    heading=None,
    direct_content="",
    order=1,
    element_index=0,
):
    return {
        "node_candidate_id": node_candidate_id,
        "document_id": "vbpl:139089",
        "document_candidate_id": "doc-candidate",
        "parent_node_candidate_id": parent,
        "node_type": node_type,
        "label_raw": label,
        "heading_text": heading or f"{node_type} {label or ''}".strip(),
        "node_order": order,
        "structure_path": [f"{node_type}:{label or order}"],
        "artifact_id": "artifact-1",
        "source_content_sha256": "a" * 64,
        "source_locator": f"content.html_elements[{element_index}]",
        "source_element_indexes": [element_index],
        "direct_content": direct_content,
        "direct_content_sha256": hashlib.sha256(direct_content.encode()).hexdigest()
        if direct_content
        else None,
        "direct_content_element_indexes": [element_index] if direct_content else [],
    }


def _walk(tmp_path, nodes, artifact_sha256_by_id=None):
    by_id = {node["node_candidate_id"]: node for node in nodes}
    for node in nodes:
        parent = by_id.get(node.get("parent_node_candidate_id"))
        if parent is not None and len(node["structure_path"]) == 1:
            node["structure_path"] = parent["structure_path"] + node["structure_path"]
    structure_path = tmp_path / "structure_candidates.jsonl"
    structure_path.write_text(
        "".join(json.dumps(node, ensure_ascii=False) + "\n" for node in nodes),
        encoding="utf-8",
    )
    files = {name: StringIO() for name in _OUTPUT_NAMES}
    counts = Counter()
    _write_structure_snapshot(
        files, counts, {}, structure_path, artifact_sha256_by_id=artifact_sha256_by_id
    )
    written = {
        name: [json.loads(line) for line in handle.getvalue().splitlines() if line]
        for name, handle in files.items()
    }
    return written, counts


def _structure_file(tmp_path, nodes):
    path = tmp_path / "structure_candidates.jsonl"
    path.write_text(
        "".join(json.dumps(node, ensure_ascii=False) + "\n" for node in nodes),
        encoding="utf-8",
    )
    return path


def test_effectivity_summary_never_promotes_partial_or_conflicting_dates():
    verified = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "REJECTED"],
            "verified_dates": {"2026-05-16"},
        }
    )
    partial = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "NEEDS_SOURCE"],
            "verified_dates": {"2026-05-16"},
        }
    )
    conflict = _summarize_effectivity(
        {
            "decisions": ["VERIFIED", "VERIFIED"],
            "verified_dates": {"2026-05-16", "2026-06-01"},
        }
    )

    assert verified["reconciliation_status"] == "VERIFIED_UNIQUE_SOURCE_DATE"
    assert partial["reconciliation_status"] == "PARTIAL_VERIFIED_SOURCE_DATE"
    assert conflict["reconciliation_status"] == "CONFLICT_MULTIPLE_VERIFIED_DATES"


def test_official_document_metadata_fills_missing_start_and_end_bounds():
    document = {
        "document_id": "document-current",
        "artifact_id": "artifact-current",
        "effective_from": "2022-01-01",
        "effective_to": "2026-09-10",
        "effectivity_status_raw": "Còn hiệu lực",
    }

    result = _metadata_effectivity(document, {"reconciliation_status": "UNRESOLVED"}, "2026-09-04")

    assert result["valid_from"] == "2022-01-01"
    assert result["valid_to"] == "2026-09-10"
    assert result["start_bound_state"] == "KNOWN"
    assert result["end_bound_state"] == "KNOWN"
    assert result["verification_status"] == "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY"
    assert result["bound_scope"] == "DOCUMENT"
    assert result["end_bound_artifact_locator"] == "$.data.effTo"


def test_source_content_verification_does_not_promote_transition_status(tmp_path):
    node = _node("article-1", "ARTICLE", direct_content="Nội dung Điều")
    written, counts = _walk(tmp_path, [node], {"artifact-1": "b" * 64})

    version = written["provision_versions.jsonl"][0]
    proof = version["source_content_verification"]
    assert proof == {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": "artifact-1",
        "artifact_sha256": "b" * 64,
        "source_content_sha256": "a" * 64,
        "version_content_sha256": hashlib.sha256("Nội dung Điều".encode()).hexdigest(),
        "source_locator": "content.html_elements[0]",
        "source_element_indexes": [0],
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }
    assert version["verification_status"] == "CANDIDATE_TRANSITION_UNRESOLVED"
    assert counts["source_content_verification:SOURCE_CONTENT_VERIFIED"] == 1


def test_source_content_verification_is_omitted_without_artifact_binding(tmp_path):
    node = _node("article-1", "ARTICLE", direct_content="Nội dung Điều")
    written, counts = _walk(tmp_path, [node])

    version = written["provision_versions.jsonl"][0]
    assert "source_content_verification" not in version
    assert version["verification_status"] == "CANDIDATE_TRANSITION_UNRESOLVED"
    assert counts["source_content_verification:SOURCE_CONTENT_PROOF_ABSENT"] == 1


def test_structure_artifact_hashes_use_manifest_id_and_current_raw_checksum(tmp_path):
    structure_dir = tmp_path / "structure"
    structure_dir.mkdir()
    raw_path = tmp_path / "official.json"
    raw_bytes = json.dumps({"data": {"updatedDate": "not-a-date"}}, separators=(",", ":")).encode()
    raw_path.write_bytes(raw_bytes)
    metadata_path = tmp_path / "metadata.json"
    metadata_bytes = json.dumps(
        {"data": {"effStatus": {"name": "Còn hiệu lực"}, "updatedDate": "2026-08-30"}},
        separators=(",", ":"),
    ).encode()
    metadata_path.write_bytes(metadata_bytes)
    candidates = structure_dir / "structure_candidates.jsonl"
    candidates.write_text('{"artifact_id":"manifest-artifact-1"}\n', encoding="utf-8")
    source_manifest = tmp_path / "source_manifest.json"
    manifest = {
        "snapshot_cutoff": "2026-09-04",
        "artifacts": [
            {
                "artifact_id": "manifest-artifact-1",
                "artifact_key": "vbpl:1",
                "source_url": "https://vbpl.example/1",
                "quality_status": "PASSED",
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "retrieved_at": "2026-09-08T10:30:00+00:00",
                "byte_size": len(raw_bytes),
                "storage_path": str(raw_path),
            },
            {
                "artifact_id": "manifest-artifact-2",
                "artifact_key": "vbpl:2",
                "source_url": "https://vbpl.example/2",
                "quality_status": "PASSED",
                "sha256": hashlib.sha256(metadata_bytes).hexdigest(),
                "retrieved_at": "2026-09-08T11:30:00+00:00",
                "byte_size": len(metadata_bytes),
                "storage_path": str(metadata_path),
            },
        ],
    }
    source_manifest.write_text(json.dumps(manifest), encoding="utf-8")
    catalog_sha256 = "c" * 64
    (structure_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "catalog_sha256": catalog_sha256,
                "manifest_path": str(source_manifest),
                "manifest_sha256": hashlib.sha256(source_manifest.read_bytes()).hexdigest(),
                "output_sha256": {
                    "structure_candidates.jsonl": hashlib.sha256(
                        candidates.read_bytes()
                    ).hexdigest()
                },
            }
        ),
        encoding="utf-8",
    )
    catalog = {
        "snapshot_cutoff": "2026-09-04",
        "artifacts": [
            {"artifact_key": "vbpl:1", "url": "https://vbpl.example/1"},
            {"artifact_key": "vbpl:2", "url": "https://vbpl.example/2"},
        ],
    }

    artifact_metadata = {}
    assert _structure_artifact_hashes(
        structure_dir, catalog, catalog_sha256, artifact_metadata, {"manifest-artifact-2"}
    ) == {
        "manifest-artifact-1": hashlib.sha256(raw_bytes).hexdigest(),
        "manifest-artifact-2": hashlib.sha256(metadata_bytes).hexdigest(),
    }
    assert artifact_metadata == {
        "manifest-artifact-1": {
            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "retrieved_at": "2026-09-08T10:30:00+00:00",
            "source_updated_at": "not-a-date",
            "source_updated_at_locator": "$.data.updatedDate",
        },
        "manifest-artifact-2": {
            "sha256": hashlib.sha256(metadata_bytes).hexdigest(),
            "retrieved_at": "2026-09-08T11:30:00+00:00",
            "source_updated_at": "2026-08-30",
            "source_updated_at_locator": "$.data.updatedDate",
        },
    }
    raw_path.write_bytes(b"changed source bytes")
    assert _structure_artifact_hashes(
        structure_dir, catalog, catalog_sha256, additional_artifact_ids={"manifest-artifact-2"}
    ) == {"manifest-artifact-2": hashlib.sha256(metadata_bytes).hexdigest()}


def test_official_document_metadata_does_not_override_conflicting_adjudication():
    document = {
        "document_id": "document-conflict",
        "artifact_id": "artifact-conflict",
        "effective_from": "2022-01-01",
        "effectivity_status_raw": "Còn hiệu lực",
    }

    assert (
        _metadata_effectivity(
            document,
            {
                "reconciliation_status": "CONFLICT_SOURCE_DECISIONS",
                "verified_dates": [],
            },
            "2026-09-04",
        )
        is None
    )


def test_official_status_assertion_keeps_document_scope_role_and_raw_update_date():
    assertion = _official_status_assertion(
        {
            "document_id": "document-vbhn",
            "artifact_id": "artifact-vbhn",
            "type_raw": "Văn bản hợp nhất",
            "effectivity_status_raw": "Còn hiệu lực",
        },
        "document-vbhn",
        {
            "artifact-vbhn": {
                "sha256": "a" * 64,
                "retrieved_at": "2026-09-08T10:30:00+00:00",
                "source_updated_at": "not-a-date",
                "source_updated_at_locator": "$.data.updatedDate",
            }
        },
    )

    expected = {
        "status_raw": "Còn hiệu lực",
        "document_id": "document-vbhn",
        "artifact_id": "artifact-vbhn",
        "artifact_locator": "$.data.effStatus.name",
        "bound_scope": "DOCUMENT",
        "observed_at": "2026-09-08T10:30:00+00:00",
        "source_role": "CONSOLIDATED_TEXT",
        "artifact_sha256": "a" * 64,
        "source_updated_at": "not-a-date",
        "source_updated_at_locator": "$.data.updatedDate",
    }
    assert {key: assertion[key] for key in expected} == expected
    assert assertion["assertion_id"].startswith("assertion:")


def test_official_status_assertion_requires_exact_document_identity():
    assert (
        _official_status_assertion(
            {
                "document_id": "document-other",
                "artifact_id": "artifact-vbhn",
                "type_raw": "Văn bản hợp nhất",
                "effectivity_status_raw": "Còn hiệu lực",
            },
            "document-vbhn",
            {"artifact-vbhn": {"sha256": "a" * 64}},
        )
        is None
    )


def test_ordinary_metadata_block_uses_only_proven_or_document_wide_action_scope():
    complete = {
        "coverage_status": "COMPLETE",
        "affected_version_ids": ["version-affected"],
        "unresolved_action_candidate_ids": ["action-scoped"],
        "_unresolved_action_scopes_validated": True,
        "unresolved_action_scopes": [
            {"action_candidate_id": "action-scoped", "blocked_version_ids": ["version-scoped"]}
        ],
    }
    assert _ordinary_metadata_blocked("version-affected", complete) is True
    assert _ordinary_metadata_blocked("version-scoped", complete) is True
    assert _ordinary_metadata_blocked("version-unrelated", complete) is False
    assert _ordinary_metadata_blocked("version-any", None) is False
    assert (
        _ordinary_metadata_blocked(
            "version-any",
            {
                "coverage_status": "CONFLICT",
                "affected_version_ids": [],
                "unresolved_action_candidate_ids": [],
            },
        )
        is True
    )
    assert (
        _ordinary_metadata_blocked(
            "version-any",
            {
                "coverage_status": "INCOMPLETE",
                "coverage_reason_code": "UNRESOLVED_ACTION_TARGETS",
                "affected_version_ids": [],
            },
        )
        is True
    )
    assert (
        _ordinary_metadata_blocked(
            "version-any",
            {
                "coverage_status": "INCOMPLETE",
                "affected_version_ids": ["version-incomplete-affected"],
                "unresolved_action_candidate_ids": [],
            },
        )
        is False
    )
    assert (
        _ordinary_metadata_blocked(
            "version-incomplete-affected",
            {
                "coverage_status": "INCOMPLETE",
                "affected_version_ids": ["version-incomplete-affected"],
                "unresolved_action_candidate_ids": [],
            },
        )
        is True
    )
    assert (
        _ordinary_metadata_blocked(
            "version-any",
            {
                "coverage_status": "INCOMPLETE",
                "affected_version_ids": [],
                "unresolved_action_candidate_ids": ["action-raw"],
            },
        )
        is True
    )
    assert (
        _ordinary_metadata_blocked(
            "version-any",
            {
                "coverage_status": "INCOMPLETE",
                "affected_version_ids": [None],
                "unresolved_action_candidate_ids": [],
            },
        )
        is True
    )
    assert (
        _ordinary_metadata_blocked(
            "version-unrelated",
            {
                "coverage_status": "INCOMPLETE",
                "affected_version_ids": [],
                "unresolved_action_candidate_ids": ["action-scoped"],
                "_unresolved_action_scopes_validated": True,
                "unresolved_action_scopes": [
                    {
                        "action_candidate_id": "action-scoped",
                        "blocked_version_ids": ["version-scoped"],
                    }
                ],
            },
        )
        is False
    )
    assert (
        _ordinary_metadata_blocked(
            "version-scoped",
            {
                "coverage_status": "INCOMPLETE",
                "affected_version_ids": [],
                "unresolved_action_candidate_ids": ["action-scoped"],
                "_unresolved_action_scopes_validated": True,
                "unresolved_action_scopes": [
                    {
                        "action_candidate_id": "action-scoped",
                        "blocked_version_ids": ["version-scoped"],
                    }
                ],
            },
        )
        is True
    )
    assert (
        _ordinary_metadata_blocked(
            "version-any",
            {
                "coverage_status": "COMPLETE",
                "affected_version_ids": [],
                "unresolved_action_candidate_ids": ["action-unbound"],
                "unresolved_action_scopes": [],
            },
        )
        is True
    )


def test_attachment_content_keeps_role_from_bound_document_identity(tmp_path):
    node = _node(
        "clause-vbhn",
        "CLAUSE",
        label="1",
        direct_content="Nội dung từ attachment.",
    )
    files = {name: StringIO() for name in _OUTPUT_NAMES}

    _write_structure_snapshot(
        files,
        Counter(),
        {},
        _structure_file(tmp_path, [node]),
        {
            node["document_id"]: {
                "document_id": node["document_id"],
                "artifact_id": "metadata-artifact",
                "type_raw": "Văn bản hợp nhất",
                "effectivity_status_raw": "Còn hiệu lực",
            }
        },
        "2026-09-04",
        artifact_metadata_by_id={
            "metadata-artifact": {
                "sha256": "b" * 64,
                "retrieved_at": "2026-09-08T10:30:00+00:00",
                "source_updated_at": "2026-08-30",
                "source_updated_at_locator": "$.data.updatedDate",
            }
        },
    )

    interval = json.loads(files["effectivity_intervals.jsonl"].getvalue())
    assert interval["document_id"] == node["document_id"]
    assert interval["source_role"] == "CONSOLIDATED_TEXT"
    assert interval["official_status_assertion"] == {
        "status_raw": "Còn hiệu lực",
        "assertion_id": interval["official_status_assertion"]["assertion_id"],
        "document_id": node["document_id"],
        "artifact_id": "metadata-artifact",
        "artifact_locator": "$.data.effStatus.name",
        "bound_scope": "DOCUMENT",
        "observed_at": "2026-09-08T10:30:00+00:00",
        "source_role": "CONSOLIDATED_TEXT",
        "artifact_sha256": "b" * 64,
        "source_updated_at": "2026-08-30",
        "source_updated_at_locator": "$.data.updatedDate",
    }
    assert interval["ordinary_metadata_blocked"] is False
    assert interval["end_bound_state"] == "UNKNOWN"
    assert interval["snapshot_eligibility"] == "UNKNOWN"


def test_current_metadata_does_not_certify_provision_end_when_start_differs():
    document = {
        "document_id": "document-current-mismatch",
        "artifact_id": "artifact-current-mismatch",
        "effective_from": "2025-06-30",
        "effective_to": None,
        "effectivity_status_raw": "Còn hiệu lực",
    }

    result = _metadata_effectivity(
        document,
        {
            "reconciliation_status": "VERIFIED_UNIQUE_SOURCE_DATE",
            "verified_dates": ["2025-07-01"],
        },
        "2026-09-04",
    )

    assert result["valid_from"] == "2025-06-30"
    assert result["end_bound_state"] == "UNKNOWN"
    assert "closure_certificate_id" not in result


def test_full_expiry_metadata_keeps_official_end_when_start_candidate_differs():
    document = {
        "document_id": "document-expired",
        "artifact_id": "artifact-expired",
        "effective_from": "2024-01-01",
        "effective_to": "2025-02-28",
        "effectivity_status_raw": "Hết hiệu lực toàn bộ",
    }

    result = _metadata_effectivity(
        document,
        {
            "reconciliation_status": "PARTIAL_VERIFIED_SOURCE_DATE",
            "verified_dates": ["2024-02-15"],
        },
        "2026-09-04",
    )

    assert result["valid_to"] == "2025-02-28"
    assert result["end_bound_state"] == "KNOWN"
    assert result["verification_status"] == "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY"


def test_partial_status_ignores_document_end_and_keeps_official_start():
    document = {
        "document_id": "document-partial",
        "artifact_id": "artifact-partial",
        "effective_from": "2024-01-01",
        "effective_to": "2025-02-28",
        "effectivity_status_raw": "Hết hiệu lực một phần",
    }

    result = _metadata_effectivity(
        document,
        {
            "reconciliation_status": "VERIFIED_UNIQUE_SOURCE_DATE",
            "verified_dates": ["2024-02-15"],
        },
        "2026-09-04",
    )

    assert result["valid_from"] == "2024-01-01"
    assert result["valid_to"] is None
    assert result["end_bound_state"] == "UNKNOWN"
    assert result["verification_status"] == "PARTIAL_START_VERIFIED_END_UNKNOWN"
    assert result["snapshot_eligibility"] == "PARTIAL_BY_OFFICIAL_STATUS"


def test_full_expiry_metadata_without_date_excludes_current_snapshot_only():
    document = {
        "document_id": "document-expired-without-date",
        "artifact_id": "artifact-expired-without-date",
        "effective_from": "2024-01-01",
        "effective_to": None,
        "effectivity_status_raw": "Hết hiệu lực toàn bộ",
    }

    result = _metadata_effectivity(document, {"reconciliation_status": "UNRESOLVED"}, "2026-09-04")

    assert result["valid_to"] is None
    assert result["end_bound_state"] == "UNKNOWN"
    assert result["snapshot_eligibility"] == "INELIGIBLE_BY_OFFICIAL_STATUS"


def test_action_coverage_rejects_complete_certificate_with_unresolved_candidates(tmp_path):
    coverage = tmp_path / "action_coverage.jsonl"
    coverage.write_text(
        json.dumps(
            {
                "document_id": "document-partial",
                "snapshot_cutoff": "2026-09-04",
                "coverage_status": "COMPLETE",
                "coverage_basis": "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT",
                "coverage_certificate_id": "coverage:document-partial:2026-09-04",
                "source_artifact_ids": ["artifact-1"],
                "verified_action_ids": [],
                "unresolved_action_candidate_ids": ["action-candidate-1"],
                "affected_version_ids": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ReconstructionError, match="còn candidate chưa giải quyết"):
        _load_action_coverage(coverage, "2026-09-04")

    row = json.loads(coverage.read_text(encoding="utf-8"))
    row["unresolved_action_candidate_ids"] = []
    coverage.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ReconstructionError, match="thiếu Action xác minh"):
        _load_action_coverage(coverage, "2026-09-04")

    row["verified_action_ids"] = ["action-add"]
    coverage.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ReconstructionError, match="thiếu version bị tác động"):
        _load_action_coverage(coverage, "2026-09-04")


def test_incomplete_coverage_does_not_trust_self_declared_scope_validation(tmp_path):
    coverage = tmp_path / "action_coverage.jsonl"
    coverage.write_text(
        json.dumps(
            {
                "document_id": "document-partial",
                "snapshot_cutoff": "2026-09-04",
                "coverage_status": "INCOMPLETE",
                "affected_version_ids": [],
                "unresolved_action_candidate_ids": ["action-candidate-1"],
                "_unresolved_action_scopes_validated": True,
                "unresolved_action_scopes": [
                    {
                        "action_candidate_id": "action-candidate-1",
                        "blocked_version_ids": [],
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    loaded, _ = _load_action_coverage(coverage, "2026-09-04")

    assert loaded["document-partial"].get("_unresolved_action_scopes_validated") is None
    assert _ordinary_metadata_blocked("version-any", loaded["document-partial"]) is True


def test_labelled_content_restores_the_marker_stripped_by_the_parser():
    clause = _node("n1", "CLAUSE", label="2", direct_content="Người lao động có quyền")
    point = _node("n2", "POINT", label="a", direct_content="Làm việc theo hợp đồng")
    article = _node("n3", "ARTICLE", label="5", direct_content="Nội dung trực tiếp")

    assert _labelled_content(clause) == "2. Người lao động có quyền"
    assert _labelled_content(point) == "a) Làm việc theo hợp đồng"
    assert _labelled_content(article) == "Nội dung trực tiếp"


def test_article_holding_only_clauses_still_gets_a_base_version(tmp_path):
    written, counts = _walk(
        tmp_path,
        [
            _node(
                "article",
                "ARTICLE",
                label="5",
                heading="Điều 5. Hợp đồng",
                order=1,
                element_index=10,
            ),
            _node(
                "clause-1",
                "CLAUSE",
                parent="article",
                label="1",
                direct_content="Khoản một.",
                order=2,
                element_index=11,
            ),
            _node(
                "clause-2",
                "CLAUSE",
                parent="article",
                label="2",
                direct_content="Khoản hai.",
                order=3,
                element_index=12,
            ),
        ],
    )

    versions = written["provision_versions.jsonl"]
    composed = [version for version in versions if version["version_kind"] == _COMPOSED]

    assert len(versions) == 3
    assert len(composed) == 1
    assert composed[0]["text_normalized"] == "Điều 5. Hợp đồng 1. Khoản một. 2. Khoản hai."
    assert composed[0]["composed_descendant_count"] == 2
    assert composed[0]["source_element_indexes"] == [10, 11, 12]
    assert "normative_gold_eligible" not in composed[0]
    assert counts["provision_versions_composed"] == 1
    assert counts["provision_identities_without_direct_content"] == 1
    assert len(written["effectivity_intervals.jsonl"]) == 3


@pytest.mark.parametrize(
    ("verified_action_ids", "affected_version_ids", "expected_state"),
    [
        ([], [], "UNKNOWN"),
        (["action-add"], [], "UNKNOWN"),
        (["action-amend"], ["version-other"], "OPEN_ENDED_VERIFIED"),
    ],
)
def test_structure_snapshot_requires_action_coverage_for_partial_open_end(
    tmp_path, verified_action_ids, affected_version_ids, expected_state
):
    node = _node(
        "partial-article",
        "ARTICLE",
        label="1",
        heading="Điều 1.",
        direct_content="Nội dung còn lại.",
    )
    node["document_id"] = "document-partial"
    documents = {
        "document-partial": {
            "document_id": "document-partial",
            "artifact_id": "artifact-1",
            "artifact_locator": "$.data",
            "effectivity_status_raw": "Hết hiệu lực một phần",
        }
    }
    files = {name: StringIO() for name in _OUTPUT_NAMES}
    counts = Counter()
    _write_structure_snapshot(
        files,
        counts,
        {
            "document-partial": {
                "reconciliation_status": "VERIFIED_UNIQUE_SOURCE_DATE",
                "verified_dates": ["2021-01-01"],
                "evidence": [{"asserting_node_candidate_id": "partial-article"}],
            }
        },
        _structure_file(tmp_path, [node]),
        documents,
        "2026-09-04",
        {
            "document-partial": {
                "coverage_status": "COMPLETE",
                "snapshot_cutoff": "2026-09-04",
                "coverage_basis": "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT",
                "coverage_certificate_id": "coverage:document-partial:2026-09-04",
                "source_artifact_ids": ["artifact-1"],
                "verified_action_ids": verified_action_ids,
                "unresolved_action_candidate_ids": [],
                "affected_version_ids": affected_version_ids,
            }
        },
    )

    interval = json.loads(files["effectivity_intervals.jsonl"].getvalue())
    assert interval["end_bound_state"] == expected_state
    if expected_state == "OPEN_ENDED_VERIFIED":
        assert interval["closure_basis"] == "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT"


def test_composition_reaches_points_nested_under_clauses(tmp_path):
    written, _ = _walk(
        tmp_path,
        [
            _node("article", "ARTICLE", label="6", heading="Điều 6.", order=1, element_index=20),
            _node("clause", "CLAUSE", parent="article", label="1", order=2, element_index=21),
            _node(
                "point",
                "POINT",
                parent="clause",
                label="a",
                direct_content="Điểm a.",
                order=3,
                element_index=22,
            ),
        ],
    )

    composed = {
        version["provision_id"]: version["text_normalized"]
        for version in written["provision_versions.jsonl"]
        if version["version_kind"] == _COMPOSED
    }

    assert len(composed) == 2
    assert set(composed.values()) == {"a) Điểm a.", "Điều 6. 1. a) Điểm a."}


def test_article_composition_preserves_heading_indexes_of_unlabelled_descendants(tmp_path):
    written, _ = _walk(
        tmp_path,
        [
            _node("article", "ARTICLE", label="1", heading="Điều 1.", element_index=20),
            _node(
                "clause",
                "CLAUSE",
                parent="article",
                heading="Khoản không có nhãn",
                order=2,
                element_index=21,
            ),
            _node(
                "point",
                "POINT",
                parent="clause",
                label="a",
                direct_content="Điểm a.",
                order=3,
                element_index=22,
            ),
        ],
    )

    article = next(
        row
        for row in written["provision_versions.jsonl"]
        if row["text_normalized"].startswith("Điều 1.")
    )
    clause = next(
        row
        for row in written["provision_versions.jsonl"]
        if row["provision_id"]
        == next(
            identity["provision_id"]
            for identity in written["provision_identities.jsonl"]
            if identity["node_type"] == "CLAUSE"
        )
    )

    assert article["source_element_indexes"] == [20, 21, 22]
    assert clause["source_element_indexes"] == [21, 22]


def test_a_node_with_its_own_content_never_gets_a_second_version(tmp_path):
    written, counts = _walk(
        tmp_path,
        [
            _node(
                "clause",
                "CLAUSE",
                label="1",
                direct_content="Người lao động có các quyền sau đây:",
                order=1,
                element_index=1,
            ),
            _node(
                "point",
                "POINT",
                parent="clause",
                label="a",
                direct_content="Làm việc.",
                order=2,
                element_index=2,
            ),
        ],
    )

    versions = written["provision_versions.jsonl"]
    provision_ids = [version["provision_id"] for version in versions]

    assert len(provision_ids) == len(set(provision_ids))
    assert Counter(version["version_kind"] for version in versions) == {
        "SOURCE_SNAPSHOT_CANDIDATE": 1,
        _COMPOSED: 1,
    }
    composed = next(v for v in versions if v["version_kind"] == _COMPOSED)
    assert composed["text_normalized"] == "Người lao động có các quyền sau đây: a) Làm việc."
    assert counts["provision_versions_composed"] == 1


def test_chapters_are_not_composed_so_article_text_is_never_duplicated_upward(tmp_path):
    written, counts = _walk(
        tmp_path,
        [
            _node("chapter", "CHAPTER", label="I", order=1, element_index=30),
            _node(
                "article",
                "ARTICLE",
                parent="chapter",
                label="1",
                direct_content="Nội dung điều.",
                order=2,
                element_index=31,
            ),
        ],
    )

    assert [version["version_kind"] for version in written["provision_versions.jsonl"]] == [
        "SOURCE_SNAPSHOT_CANDIDATE"
    ]
    assert counts["provision_versions_composed"] == 0
    assert counts["provision_identities"] == 2


def test_a_new_document_closes_the_previous_open_path(tmp_path):
    first = _node("article-a", "ARTICLE", label="1", heading="Điều 1.", order=1, element_index=40)
    clause = _node(
        "clause-a",
        "CLAUSE",
        parent="article-a",
        label="1",
        direct_content="Khoản của văn bản trước.",
        order=2,
        element_index=41,
    )
    second = _node("article-b", "ARTICLE", label="1", order=1, element_index=0)
    second["document_id"] = "vbpl:200000"
    second["direct_content"] = "Điều độc lập."
    second["direct_content_sha256"] = hashlib.sha256(second["direct_content"].encode()).hexdigest()
    second["direct_content_element_indexes"] = [0]

    written, counts = _walk(tmp_path, [first, clause, second])

    kinds = Counter(version["version_kind"] for version in written["provision_versions.jsonl"])

    assert kinds[_COMPOSED] == 1
    assert kinds["SOURCE_SNAPSHOT_CANDIDATE"] == 2
    assert counts["provision_identities"] == 3


@pytest.mark.parametrize(
    "field,value",
    [
        ("artifact_id", "other"),
        ("document_id", "other"),
        ("parent_node_candidate_id", "missing"),
        ("direct_content_sha256", "0" * 64),
    ],
)
def test_invalid_source_tree_is_rejected(tmp_path, field, value):
    parent = _node("parent", "ARTICLE", label="1", element_index=1)
    child = _node(
        "child",
        "CLAUSE",
        parent="parent",
        label="1",
        direct_content="Nội dung",
        element_index=2,
        order=2,
    )
    child[field] = value
    with pytest.raises(ReconstructionError):
        _walk(tmp_path, [parent, child])


def test_conflicting_decision_is_not_downgraded_to_unknown():
    summary = _summarize_effectivity(
        {"decisions": ["VERIFIED", "CONFLICT"], "verified_dates": {"2026-01-01"}}
    )
    assert summary["reconciliation_status"].startswith("CONFLICT")


def test_empty_descendants_do_not_create_a_label_only_version(tmp_path):
    written, _ = _walk(
        tmp_path,
        [
            _node("a", "ARTICLE", label="1", element_index=1),
            _node("b", "CLAUSE", parent="a", label="1", order=2, element_index=2),
            _node("c", "POINT", parent="b", label="a", order=3, element_index=3),
        ],
    )
    assert written["provision_versions.jsonl"] == []


def test_parent_content_after_child_requires_reparse(tmp_path):
    parent = _node("a", "ARTICLE", label="1", direct_content="Đoạn sau điểm", element_index=1)
    parent["direct_content_element_indexes"] = [5]
    child = _node(
        "b", "CLAUSE", parent="a", label="1", direct_content="Đoạn trước", order=2, element_index=2
    )
    with pytest.raises(ReconstructionError, match="source order"):
        _walk(tmp_path, [parent, child])
