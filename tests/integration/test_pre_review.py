import csv
import hashlib
import json

import pytest

from labor_law_rag.temporal.manual_double_review import (
    _REVIEW_FIELDS,
    _case_checksum,
)
from labor_law_rag.temporal.manual_review_master import _sha256
from labor_law_rag.temporal.pre_review import _artifact_check, build_pre_review_audit


def _write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _setup_review(tmp_path):
    raw = tmp_path / "raw.json"
    source_span = "Văn bản này hết hiệu lực kể từ ngày 01 tháng 01 năm 2020."
    raw.write_text(
        json.dumps({"data": {"documentContent": {"content": f"<p>{source_span}</p>"}}}),
        encoding="utf-8",
    )
    master = {
        "review_case_id": "critical",
        "case_type": "BOUNDARY_END_BOUND",
        "requires_user_decision": "true",
        "priority": "CRITICAL",
        "reason_code": "FULL_EXPIRY_DATE_MISSING",
        "source_version_id": "version-1",
        "source_document_number": "01/2020/TT-X",
        "source_document_title": "Văn bản thử",
        "target_document_number": "",
        "target_document_title": "",
        "subject_id": "relation-1",
        "legal_object_type": "PROVISION_VERSION",
        "workflow_action": "REVIEW_END_BOUND",
        "allowed_decisions": "VERIFIED | UNKNOWN",
        "artifact_key": "vbpl-test-record",
        "artifact_sha256": _sha256(raw),
        "official_source_url": "https://vbpl-bientap-gateway.moj.gov.vn/api/test",
        "storage_path": raw.relative_to(tmp_path).as_posix(),
        "artifact_locator": "$.data.documentContent.content.html_elements[0]",
        "source_span_start": "0",
        "source_span_end": str(len(source_span.casefold())),
        "source_span_text": source_span,
        "normative_graph_eligible": "false",
    }
    master_path = tmp_path / "master.csv"
    _write_csv(master_path, list(master), [master])

    evidence = {
        "target_identity_candidates_json": "[]",
        "temporal_context_json": "{}",
        "counter_evidence_actions_json": "[]",
        "base_rule_context_json": "",
    }
    checksum = _case_checksum(master | evidence)
    packet_dir = tmp_path / "packets"
    packet_dir.mkdir()
    packet_hashes = {}
    for slot in ("A", "B"):
        packet_source = master | evidence
        row = {field: packet_source.get(field, "") for field in _REVIEW_FIELDS}
        row |= {
            "review_batch_id": "batch",
            "reviewer_slot": slot,
            "review_order": "1",
            "audit_scope": "CRITICAL_DECISION",
            "selection_stratum": "CRITICAL",
            "case_checksum": checksum,
            "master_sha256": _sha256(master_path),
        }
        path = packet_dir / f"reviewer_{slot}.csv"
        _write_csv(path, list(_REVIEW_FIELDS), [row])
        packet_hashes[path.name] = _sha256(path)
    (packet_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "READY_FOR_INDEPENDENT_REVIEW",
                "review_batch_id": "batch",
                "master_csv": master_path.relative_to(tmp_path).as_posix(),
                "master_sha256": _sha256(master_path),
                "case_set_sha256": hashlib.sha256(b"critical").hexdigest(),
                "counts": {"cases_per_reviewer": 1},
                "base_rule_review": None,
                "output_sha256": packet_hashes,
            }
        ),
        encoding="utf-8",
    )

    relation_dir = tmp_path / "relations"
    relation_dir.mkdir()
    decision = {
        "relation_candidate_id": "relation-1",
        "review_status": "REVIEWED_UNRESOLVED",
        "source_external_id": "10",
        "target_external_id": "20",
        "target_number_raw": "02/2020/TT-X",
        "target_title_raw": "Văn bản đích",
        "relation_type_candidate": "REFERENCES",
        "source_span_candidates": 1,
        "official_fulltext_number_matches": 1,
        "manual_review_decision": {"review_reason_code": "MISSING_VERIFIED_ENDPOINT"},
    }
    decisions_path = relation_dir / "domain_relation_decisions.jsonl"
    decisions_path.write_text(json.dumps(decision) + "\n", encoding="utf-8")
    (relation_dir / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": "2026-08-04",
                "output_sha256": {decisions_path.name: _sha256(decisions_path)},
            }
        ),
        encoding="utf-8",
    )
    return packet_dir, relation_dir, tmp_path / "output"


def test_artifact_check_rejects_span_from_a_different_html_element(tmp_path):
    artifact = tmp_path / "source.json"
    artifact.write_text(
        json.dumps(
            {
                "data": {
                    "documentContent": {
                        "content": "<p>First paragraph.</p><p>Second paragraph.</p>"
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    row = {
        "storage_path": artifact.as_posix(),
        "artifact_locator": "$.data.documentContent.content.html_elements[0]",
        "artifact_sha256": _sha256(artifact),
        "official_source_url": "https://vbpl.gov.vn/document/1",
        "source_span_start": "0",
        "source_span_end": str(len("Second paragraph.")),
        "source_span_text": "Second paragraph.",
    }

    result = _artifact_check(tmp_path, row, {})

    assert result["locator_and_span_check"] == "FAIL"


def _write_resolutions(tmp_path, resolution):
    path = tmp_path / "endpoint-resolutions.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "snapshot_cutoff": "2026-08-04",
                "resolutions": [resolution],
            }
        ),
        encoding="utf-8",
    )
    return path


def _write_manifest(tmp_path, artifact, content, suffix):
    raw = tmp_path / f"endpoint.{suffix}"
    if isinstance(content, dict):
        raw.write_text(json.dumps(content), encoding="utf-8")
    else:
        raw.write_text(content, encoding="utf-8")
    path = tmp_path / "endpoint-manifest.json"
    path.write_text(
        json.dumps(
            {
                "artifacts": [
                    artifact
                    | {
                        "quality_status": "PASSED",
                        "storage_path": raw.relative_to(tmp_path).as_posix(),
                        "sha256": _sha256(raw),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return path


def test_pre_review_checks_packet_and_keeps_endpoint_audit_candidate_only(tmp_path):
    packet_dir, relation_dir, output_dir = _setup_review(tmp_path)

    run = build_pre_review_audit(packet_dir, relation_dir, output_dir, project_root=tmp_path)

    assert run["status"] == "READY_FOR_INDEPENDENT_REVIEW"
    assert run["counts"]["packet"]["machine_preflight:PASS"] == 1
    assert run["counts"]["relation"]["unique_endpoint_fallback_candidates"] == 1
    assert run["human_decision_fields_written"] == 0
    catalog = json.loads((output_dir / "official_endpoint_fallback_catalog.json").read_text())
    assert catalog["artifacts"][0]["selection_verification_status"] == "CANDIDATE"
    assert "normative_gold_eligible" not in catalog["selection_provenance"]


def test_pre_review_maps_legacy_id_to_current_phapluat_id(tmp_path):
    packet_dir, relation_dir, output_dir = _setup_review(tmp_path)
    url = "https://phapluat.gov.vn/api/legal-documents/detail?docGUId=current-20&tabName=tomtat"
    resolutions = _write_resolutions(
        tmp_path,
        {
            "legacy_external_id": "20",
            "expected_document_number": "02/2020/TT-X",
            "source": "phapluat",
            "resolved_external_id": "current-20",
            "url": url,
            "locator": "https://phapluat.gov.vn/legal-documents/current-20?tabName=noidung",
        },
    )
    manifest = _write_manifest(
        tmp_path,
        {
            "artifact_key": "phapluat-endpoint-20-detail",
            "source": "phapluat",
            "source_url": url,
            "related_via": "20",
            "document_key": "02/2020/TT-X",
        },
        {
            "success": True,
            "data": {
                "docGUId": "current-20",
                "docIdentity": "02/2020/TT-X",
                "docName": "Văn bản đích",
            },
        },
        "json",
    )

    run = build_pre_review_audit(
        packet_dir,
        relation_dir,
        output_dir,
        project_root=tmp_path,
        endpoint_manifest=manifest,
        endpoint_resolutions=resolutions,
    )

    assert run["counts"]["relation"]["unique_identity_matched_endpoint_fallbacks"] == 1
    row = json.loads((output_dir / "relation_false_negative_audit.jsonl").read_text())
    assert row["official_endpoint_evidence"]["external_id"] == "20"
    assert row["official_endpoint_evidence"]["resolved_external_id"] == "current-20"
    catalog = json.loads((output_dir / "official_endpoint_fallback_catalog.json").read_text())
    assert catalog["artifacts"][0]["url"] == url


def test_pre_review_accepts_official_congbao_endpoint(tmp_path):
    packet_dir, relation_dir, output_dir = _setup_review(tmp_path)
    url = "https://congbao.chinhphu.vn/van-ban/test-1.htm"
    resolutions = _write_resolutions(
        tmp_path,
        {
            "legacy_external_id": "20",
            "expected_document_number": "02/2020/TT-X",
            "source": "congbao",
            "url": url,
            "locator": url,
        },
    )
    manifest = _write_manifest(
        tmp_path,
        {
            "artifact_key": "phapluat-endpoint-20-detail",
            "source": "congbao",
            "source_url": url,
            "related_via": "20",
            "document_key": "02/2020/TT-X",
        },
        "<html><h1>Văn bản 02/2020/TT-X</h1></html>",
        "html",
    )

    run = build_pre_review_audit(
        packet_dir,
        relation_dir,
        output_dir,
        project_root=tmp_path,
        endpoint_manifest=manifest,
        endpoint_resolutions=resolutions,
    )

    assert run["counts"]["relation"]["unique_identity_matched_endpoint_fallbacks"] == 1
    row = json.loads((output_dir / "relation_false_negative_audit.jsonl").read_text())
    assert row["official_endpoint_evidence"]["source"] == "congbao"


def test_pre_review_rejects_phapluat_resolved_id_conflict(tmp_path):
    packet_dir, relation_dir, output_dir = _setup_review(tmp_path)
    url = "https://phapluat.gov.vn/api/legal-documents/detail?docGUId=current-20&tabName=tomtat"
    resolutions = _write_resolutions(
        tmp_path,
        {
            "legacy_external_id": "20",
            "expected_document_number": "02/2020/TT-X",
            "source": "phapluat",
            "resolved_external_id": "current-20",
            "url": url,
            "locator": "https://phapluat.gov.vn/legal-documents/current-20?tabName=noidung",
        },
    )
    manifest = _write_manifest(
        tmp_path,
        {
            "artifact_key": "phapluat-endpoint-20-detail",
            "source": "phapluat",
            "source_url": url,
            "related_via": "20",
            "document_key": "02/2020/TT-X",
        },
        {
            "success": True,
            "data": {"docGUId": "wrong", "docIdentity": "02/2020/TT-X", "docName": "Sai"},
        },
        "json",
    )

    with pytest.raises(ValueError, match="sai identity"):
        build_pre_review_audit(
            packet_dir,
            relation_dir,
            output_dir,
            project_root=tmp_path,
            endpoint_manifest=manifest,
            endpoint_resolutions=resolutions,
        )


def test_pre_review_rejects_congbao_document_number_conflict(tmp_path):
    packet_dir, relation_dir, output_dir = _setup_review(tmp_path)
    url = "https://congbao.chinhphu.vn/van-ban/test-1.htm"
    resolutions = _write_resolutions(
        tmp_path,
        {
            "legacy_external_id": "20",
            "expected_document_number": "02/2020/TT-X",
            "source": "congbao",
            "url": url,
            "locator": url,
        },
    )
    manifest = _write_manifest(
        tmp_path,
        {
            "artifact_key": "phapluat-endpoint-20-detail",
            "source": "congbao",
            "source_url": url,
            "related_via": "20",
            "document_key": "02/2020/TT-X",
        },
        "<html>Không có số hiệu kỳ vọng</html>",
        "html",
    )

    with pytest.raises(ValueError, match="sai số hiệu"):
        build_pre_review_audit(
            packet_dir,
            relation_dir,
            output_dir,
            project_root=tmp_path,
            endpoint_manifest=manifest,
            endpoint_resolutions=resolutions,
        )


def test_pre_review_rejects_missing_phapluat_document_number(tmp_path):
    packet_dir, relation_dir, output_dir = _setup_review(tmp_path)
    url = "https://phapluat.gov.vn/api/legal-documents/detail?docGUId=current-20&tabName=tomtat"
    resolutions = _write_resolutions(
        tmp_path,
        {
            "legacy_external_id": "20",
            "expected_document_number": "02/2020/TT-X",
            "source": "phapluat",
            "resolved_external_id": "current-20",
            "url": url,
            "locator": "https://phapluat.gov.vn/legal-documents/current-20?tabName=noidung",
        },
    )
    manifest = _write_manifest(
        tmp_path,
        {
            "artifact_key": "phapluat-endpoint-20-detail",
            "source": "phapluat",
            "source_url": url,
            "related_via": "20",
            "document_key": "02/2020/TT-X",
        },
        {"success": True, "data": {"docGUId": "current-20", "docName": "Văn bản đích"}},
        "json",
    )

    with pytest.raises(ValueError, match="sai số hiệu"):
        build_pre_review_audit(
            packet_dir,
            relation_dir,
            output_dir,
            project_root=tmp_path,
            endpoint_manifest=manifest,
            endpoint_resolutions=resolutions,
        )


def test_pre_review_keeps_legacy_phapluat_manifest_compatible(tmp_path):
    packet_dir, relation_dir, output_dir = _setup_review(tmp_path)
    url = "https://phapluat.gov.vn/api/legal-documents/detail?docGUId=20&tabName=tomtat"
    manifest = _write_manifest(
        tmp_path,
        {
            "artifact_key": "phapluat-endpoint-20-detail",
            "source": "phapluat",
            "source_url": url,
            "document_key": "02/2020/TT-X",
        },
        {
            "success": True,
            "data": {
                "docGUId": "20",
                "docIdentity": "02/2020/TT-X",
                "docName": "Văn bản đích",
            },
        },
        "json",
    )

    run = build_pre_review_audit(
        packet_dir,
        relation_dir,
        output_dir,
        project_root=tmp_path,
        endpoint_manifest=manifest,
    )

    assert run["counts"]["relation"]["unique_identity_matched_endpoint_fallbacks"] == 1


def test_pre_review_rejects_legacy_phapluat_manifest_from_unofficial_host(tmp_path):
    packet_dir, relation_dir, output_dir = _setup_review(tmp_path)
    url = "https://attacker.example/api/legal-documents/detail?docGUId=20&tabName=tomtat"
    manifest = _write_manifest(
        tmp_path,
        {
            "artifact_key": "phapluat-endpoint-20-detail",
            "source": "phapluat",
            "source_url": url,
            "document_key": "02/2020/TT-X",
        },
        {
            "success": True,
            "data": {
                "docGUId": "20",
                "docIdentity": "02/2020/TT-X",
                "docName": "Văn bản đích",
            },
        },
        "json",
    )

    with pytest.raises(ValueError, match="sai nguồn Pháp Luật"):
        build_pre_review_audit(
            packet_dir,
            relation_dir,
            output_dir,
            project_root=tmp_path,
            endpoint_manifest=manifest,
        )
