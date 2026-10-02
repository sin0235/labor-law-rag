import hashlib
import json
from datetime import UTC, datetime
from zipfile import ZipFile

import pytest

from labor_law_rag.cross_document.source_coverage import (
    _TOPICS,
    SourceCoverageError,
    _deduplicate_support,
    _document_key_match,
    _is_fallback_eligible,
    _verify_manifest,
    build_source_coverage,
)
from labor_law_rag.temporal.normative_closure import (
    NormativeClosureError,
    _verify_review_decisions_applied,
)


def test_source_coverage_reads_only_three_phapdien_topics():
    assert _TOPICS == {"2.1": "Bảo hiểm xã hội", "20.2": "Lao động", "20.4": "Việc làm"}


def test_fallback_is_limited_to_seed_or_verified_expanded_endpoint():
    assert _is_fallback_eligible({"selection_reason": "required_seed"})
    assert not _is_fallback_eligible({"selection_reason": "verified_relation"})
    assert _is_fallback_eligible(
        {"catalog_stage": "EXPANDED", "selection_verification_status": "VERIFIED"}
    )
    assert not _is_fallback_eligible({"selection_reason": "relation_candidate"})


def test_document_key_match_handles_official_case_and_diacritic_variants():
    assert _document_key_match("02/2011/QĐ-TTg", "02/2011/QĐ-TTG")
    assert _document_key_match("101/2014/TTLT-BQP-BCA-BLĐTBXH -", "101/2014/TTLT-BQP-BCA-BLĐTBXH")
    assert not _document_key_match("Không số", "KHONG-SO")


def test_source_support_aliases_do_not_count_one_raw_twice():
    support = [
        {
            "source": "congbao",
            "artifact_key": "alias-a",
            "artifact_sha256": "a" * 64,
            "locator": "url",
        },
        {
            "source": "congbao",
            "artifact_key": "alias-b",
            "artifact_sha256": "a" * 64,
            "locator": "url",
        },
        {
            "source": "congbao",
            "artifact_key": "revision",
            "artifact_sha256": "b" * 64,
            "locator": "url",
        },
    ]

    assert [item["artifact_key"] for item in _deduplicate_support(support)] == [
        "alias-a",
        "revision",
    ]


def test_manifest_requires_success_and_catalog_hash(tmp_path):
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text("{}", encoding="utf-8")
    catalog_hash = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    catalog = {"snapshot_cutoff": "2026-09-03"}
    manifest = {
        "schema_version": 3,
        "status": "SUCCEEDED",
        "snapshot_cutoff": "2026-09-03",
        "active_catalog_sha256": catalog_hash,
        "catalog_sha256": catalog_hash,
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert _verify_manifest(path, catalog, catalog_hash)["status"] == "SUCCEEDED"
    manifest["status"] = "PARTIAL"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(SourceCoverageError):
        _verify_manifest(path, catalog, catalog_hash)


@pytest.mark.parametrize("unresolved", [False, True])
def test_source_coverage_accepts_moit_as_official_fallback(tmp_path, unresolved):
    cutoff = datetime.now(UTC).date().isoformat()
    scope_path = tmp_path / "scope.json"
    scope_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "snapshot_cutoff": cutoff,
                "timezone": "Asia/Ho_Chi_Minh",
            }
        ),
        encoding="utf-8",
    )
    scope_hash = hashlib.sha256(scope_path.read_bytes()).hexdigest()

    raw_dir = tmp_path / "raw"
    phapdien_path = raw_dir / "phapdien.zip"
    phapdien_path.parent.mkdir()
    with ZipFile(phapdien_path, "w") as archive:
        for code, title in _TOPICS.items():
            archive.writestr(f"demuc/{code}.html", f"Đề mục {code}<br />{title}")
    vbpl_path = raw_dir / "vbpl.json"
    vbpl_path.write_text(
        json.dumps(
            {
                "success": True,
                "statusCode": 200,
                "data": {"id": "14589", "docNum": "03/2007/TT-BLĐTBXH"},
            }
        ),
        encoding="utf-8",
    )
    moit_path = raw_dir / "03-2007.doc"
    moit_path.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"official fallback")

    def policy(url, host):
        return {
            "source_url": url,
            "access": "public_ungated",
            "license": "not_declared",
            "revision": None,
            "limitations": ["Nguồn kiểm thử."],
            "allowed_hosts": [host],
        }

    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": cutoff,
        "catalog_lineage": {
            "scope_config_sha256": scope_hash,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {
            "vbpl": policy("https://vbpl.example/", "vbpl.example"),
            "phapdien": policy("https://phapdien.example/", "phapdien.example"),
            "moit": policy("https://moit.gov.vn/", "moit.gov.vn"),
        },
        "artifacts": [
            {
                "artifact_key": "phapdien-snapshot",
                "source": "phapdien",
                "source_id": "phapdien-snapshot",
                "document_key": "phapdien-snapshot",
                "domain_clusters": ["HDLD_LIFECYCLE"],
                "role": "structure_snapshot",
                "selection_reason": "static_seed",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "url": "https://phapdien.example/snapshot.zip",
                "expected_media_types": ["application/zip"],
                "expected_magic_hex": "504b0304",
                "min_bytes": 1,
            },
            {
                "artifact_key": "vbpl-14589-record",
                "source": "vbpl",
                "source_id": "14589",
                "document_key": "03/2007/TT-BLĐTBXH",
                "domain_clusters": ["BHXH_HDLD"],
                "role": "required_seed",
                "selection_reason": "required_seed",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "url": "https://vbpl.example/doc/14589",
                "expected_media_types": ["application/json"],
                "required_json_paths": ["success", "statusCode", "data.id", "data.docNum"],
            },
            {
                "artifact_key": "moit-03-2007-tt-bldtbxh-doc",
                "source": "moit",
                "source_id": "moit-03-2007-tt-bldtbxh",
                "document_key": "03/2007/TT-BLĐTBXH",
                "domain_clusters": ["BHXH_HDLD"],
                "role": "official_fallback_fulltext",
                "selection_reason": "static_seed",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "url": "https://moit.gov.vn/03-2007.doc",
                "expected_media_types": ["application/msword"],
                "expected_magic_hex": "d0cf11e0a1b11ae1",
                "min_bytes": 1,
            },
        ],
    }
    if unresolved:
        catalog["artifacts"].pop()
        catalog["artifacts"][1]["selection_reason"] = "relation_candidate"
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    catalog_hash = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "status": "SUCCEEDED",
                "snapshot_cutoff": cutoff,
                "active_catalog_sha256": catalog_hash,
                "catalog_sha256": catalog_hash,
                "artifacts": [
                    {
                        "artifact_key": key,
                        "source": {
                            "phapdien-snapshot": "phapdien",
                            "vbpl-14589-record": "vbpl",
                            "moit-03-2007-tt-bldtbxh-doc": "moit",
                        }[key],
                        "quality_status": "PASSED",
                        "storage_path": path.as_posix(),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                    for key, path in (
                        ("phapdien-snapshot", phapdien_path),
                        ("vbpl-14589-record", vbpl_path),
                        ("moit-03-2007-tt-bldtbxh-doc", moit_path),
                    )
                ],
            }
        ),
        encoding="utf-8",
    )

    output_dir = tmp_path / "coverage"
    report = build_source_coverage(scope_path, catalog_path, manifest_path, output_dir)
    coverage_path = output_dir / "document_source_coverage.jsonl"
    gap_path = output_dir / "official_source_gap_queue.jsonl"
    run = json.loads((output_dir / "run.json").read_text(encoding="utf-8"))
    assert run["status"] == "SUCCEEDED"
    assert run["snapshot_cutoff"] == cutoff
    assert run["catalog_sha256"] == catalog_hash
    assert (
        run["inputs"]["source_manifest"]["sha256"]
        == hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    )
    assert report["output_sha256"] == {
        coverage_path.name: hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
        gap_path.name: hashlib.sha256(gap_path.read_bytes()).hexdigest(),
    }
    assert (
        run["output_sha256"]["source_coverage_report.json"]
        == hashlib.sha256((output_dir / "source_coverage_report.json").read_bytes()).hexdigest()
    )
    if unresolved:
        assert report["coverage_status_counts"] == {"UNRESOLVED": 1}
        assert report["unresolved_artifacts"] == 1
        assert report["fallback_candidate_count"] == 0
        return

    assert report["coverage_status_counts"] == {"OFFICIAL_FALLBACK_ONLY": 1}
    row = json.loads((output_dir / "document_source_coverage.jsonl").read_text(encoding="utf-8"))
    assert row["source_coverage_status"] == "OFFICIAL_FALLBACK_ONLY"
    assert row["official_source_support"][0]["source"] == "moit"
    assert not (output_dir / "official_source_gap_queue.jsonl").read_text(encoding="utf-8")
    review_resolution_path = tmp_path / "review_resolution.jsonl"
    review_resolution = {
        "review_case_id": "SOURCE_COVERAGE:vbpl-14589-record",
        "case_type": "SOURCE_COVERAGE",
        "case_checksum": "c" * 64,
        "final_decision": "OFFICIAL_FALLBACK_ONLY",
        "decision_basis": "Nguồn fallback chính thức đã đối chiếu.",
        "decided_at": "2026-09-24T12:00:00Z",
        "reviewers": ["Reviewer A", "Reviewer B"],
        "review_evidence": {"input": {"subject_id": "14589"}},
    }
    review_resolution_path.write_text(
        json.dumps(review_resolution, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    resolution_hash = hashlib.sha256(review_resolution_path.read_bytes()).hexdigest()
    (tmp_path / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": cutoff,
                "catalog_sha256": catalog_hash,
                "output_sha256": {review_resolution_path.name: resolution_hash},
            }
        ),
        encoding="utf-8",
    )
    reviewed_output = tmp_path / "coverage-reviewed"
    build_source_coverage(
        scope_path,
        catalog_path,
        manifest_path,
        reviewed_output,
        review_resolution_path=review_resolution_path,
    )
    applied = _verify_review_decisions_applied(
        tmp_path,
        {
            "snapshot_cutoff": cutoff,
            "catalog_sha256": catalog_hash,
            "inputs": {
                "source_coverage": {"path": reviewed_output.relative_to(tmp_path).as_posix()},
                "source_manifest": {
                    "path": manifest_path.relative_to(tmp_path).as_posix(),
                    "sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                },
                "review_resolution": {
                    "path": review_resolution_path.relative_to(tmp_path).as_posix(),
                    "sha256": resolution_hash,
                },
            },
        },
        [review_resolution],
        None,
    )
    assert applied["by_case_type"] == {"SOURCE_COVERAGE": 1}
    coverage_path = reviewed_output / "document_source_coverage.jsonl"
    coverage_path.write_text(
        coverage_path.read_text().replace("OFFICIAL_FALLBACK_ONLY", "UNRESOLVED")
    )
    with pytest.raises(NormativeClosureError, match="SOURCE_COVERAGE output checksum"):
        _verify_review_decisions_applied(
            tmp_path,
            {
                "snapshot_cutoff": cutoff,
                "catalog_sha256": catalog_hash,
                "inputs": {
                    "source_coverage": {"path": reviewed_output.relative_to(tmp_path).as_posix()},
                    "source_manifest": {
                        "path": manifest_path.relative_to(tmp_path).as_posix(),
                        "sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                    },
                    "review_resolution": {
                        "path": review_resolution_path.relative_to(tmp_path).as_posix(),
                        "sha256": resolution_hash,
                    },
                },
            },
            [review_resolution],
            None,
        )


def test_source_coverage_keeps_durable_unresolved_decision(tmp_path, monkeypatch):
    cutoff = datetime.now(UTC).date().isoformat()
    scope_path = tmp_path / "scope.json"
    scope_path.write_text(
        json.dumps(
            {
                "schema_version": 2,
                "snapshot_cutoff": cutoff,
                "timezone": "Asia/Ho_Chi_Minh",
            }
        ),
        encoding="utf-8",
    )
    scope_hash = hashlib.sha256(scope_path.read_bytes()).hexdigest()

    phapdien_path = tmp_path / "phapdien.zip"
    phapdien_path.write_bytes(b"phapdien")
    vbpl_path = tmp_path / "vbpl.json"
    vbpl_path.write_bytes(b"vbpl")

    def policy(host):
        return {
            "source_url": f"https://{host}/",
            "access": "public_ungated",
            "license": "not_declared",
            "revision": None,
            "limitations": ["Nguồn kiểm thử."],
            "allowed_hosts": [host],
        }

    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": cutoff,
        "catalog_lineage": {
            "scope_config_sha256": scope_hash,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {
            "phapdien": policy("phapdien.example"),
            "vbpl": policy("vbpl.example"),
        },
        "artifacts": [
            {
                "artifact_key": "phapdien-snapshot",
                "source": "phapdien",
                "source_id": "phapdien-snapshot",
                "document_key": "phapdien-snapshot",
                "domain_clusters": ["HDLD_LIFECYCLE"],
                "role": "structure_snapshot",
                "selection_reason": "static_seed",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "url": "https://phapdien.example/snapshot.zip",
            },
            {
                "artifact_key": "vbpl-17362-record",
                "source": "vbpl",
                "source_id": "17362",
                "document_key": "21/2003/TT-BLĐTBXH",
                "domain_clusters": ["HDLD_LIFECYCLE"],
                "role": "required_seed",
                "selection_reason": "required_seed",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "url": "https://vbpl.example/doc/17362",
            },
        ],
    }
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    catalog_hash = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "status": "SUCCEEDED",
                "snapshot_cutoff": cutoff,
                "active_catalog_sha256": catalog_hash,
                "catalog_sha256": catalog_hash,
                "artifacts": [
                    {
                        "artifact_key": key,
                        "quality_status": "PASSED",
                        "storage_path": path.as_posix(),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                    for key, path in (
                        ("phapdien-snapshot", phapdien_path),
                        ("vbpl-17362-record", vbpl_path),
                    )
                ],
            }
        ),
        encoding="utf-8",
    )
    decision_path = tmp_path / "gap_decisions.json"
    decision_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "snapshot_cutoff": cutoff,
                "catalog_sha256": catalog_hash,
                "decisions": [
                    {
                        "artifact_key": "vbpl-17362-record",
                        "resolution_decision": "RETAIN_CORPUS_ONLY",
                        "unresolved_reason": "NO_DIRECT_OFFICIAL_SOURCE_FOUND",
                        "reviewer": "Trần Phúc Toàn",
                        "decided_at": "2026-09-05T17:07:37+07:00",
                        "normative_gold_eligible": False,
                        "notes": "Chưa tìm được artifact gốc từ nguồn chính thức độc lập.",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "labor_law_rag.cross_document.source_coverage._phapdien_support",
        lambda *args: ({}, []),
    )

    output_dir = tmp_path / "coverage"
    build_source_coverage(
        scope_path,
        catalog_path,
        manifest_path,
        output_dir,
        decisions_path=decision_path,
    )

    row = json.loads((output_dir / "document_source_coverage.jsonl").read_text(encoding="utf-8"))
    assert row["resolution_decision"] == "RETAIN_CORPUS_ONLY"
    assert row["unresolved_reason"] == "NO_DIRECT_OFFICIAL_SOURCE_FOUND"
    gap = json.loads((output_dir / "official_source_gap_queue.jsonl").read_text(encoding="utf-8"))
    assert gap["reviewer"] == "Trần Phúc Toàn"
    assert "normative_gold_eligible" not in gap

    review_resolution_path = tmp_path / "review_resolution.jsonl"
    review_resolution_path.write_text(
        json.dumps(
            {
                "review_case_id": "SOURCE_COVERAGE:vbpl-17362-record",
                "case_type": "SOURCE_COVERAGE",
                "case_checksum": "a" * 64,
                "final_decision": "KEEP_UNRESOLVED",
                "decision_basis": "Không tìm thấy nguồn chính thức trực tiếp.",
                "decided_at": "2026-09-24T12:00:00Z",
                "reviewers": ["Reviewer A", "Reviewer B"],
                "review_evidence": {"input": {"subject_id": "17362"}},
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    resolution_hash = hashlib.sha256(review_resolution_path.read_bytes()).hexdigest()
    (tmp_path / "run.json").write_text(
        json.dumps(
            {
                "status": "SUCCEEDED",
                "snapshot_cutoff": cutoff,
                "catalog_sha256": catalog_hash,
                "output_sha256": {review_resolution_path.name: resolution_hash},
            }
        ),
        encoding="utf-8",
    )
    reviewed_output = tmp_path / "coverage-reviewed"
    build_source_coverage(
        scope_path,
        catalog_path,
        manifest_path,
        reviewed_output,
        review_resolution_path=review_resolution_path,
    )
    reviewed_row = json.loads(
        (reviewed_output / "document_source_coverage.jsonl").read_text(encoding="utf-8")
    )
    reviewed_run = json.loads((reviewed_output / "run.json").read_text(encoding="utf-8"))
    assert reviewed_row["final_decision"] == "KEEP_UNRESOLVED"
    assert reviewed_row["case_checksum"] == "a" * 64
    assert reviewed_run["inputs"]["review_resolution"]["sha256"] == resolution_hash
    applied = _verify_review_decisions_applied(
        tmp_path,
        {
            "snapshot_cutoff": cutoff,
            "catalog_sha256": catalog_hash,
            "inputs": {
                "source_coverage": {"path": reviewed_output.relative_to(tmp_path).as_posix()},
                "source_manifest": {
                    "path": manifest_path.relative_to(tmp_path).as_posix(),
                    "sha256": hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                },
                "review_resolution": {
                    "path": review_resolution_path.relative_to(tmp_path).as_posix(),
                    "sha256": resolution_hash,
                },
            },
        },
        [json.loads(review_resolution_path.read_text(encoding="utf-8"))],
        [
            {
                "review_case_id": "SOURCE_COVERAGE:vbpl-17362-record",
                "impact_scope": "source coverage only",
                "normative_path_excluded": True,
                "blocker_codes": [],
            }
        ],
    )
    assert applied["by_case_type"] == {"SOURCE_COVERAGE": 1}
