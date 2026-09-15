import hashlib
import json
import re
from pathlib import Path

import pytest

from labor_law_rag.ingestion.acquire import validate_catalog
from labor_law_rag.ingestion.catalog import (
    CatalogBuildError,
    _metadata_candidates,
    _write_catalog,
    build_expanded_catalog,
    build_seed_catalog,
)
from labor_law_rag.ingestion.catalog import (
    main as catalog_main,
)

duckdb = pytest.importorskip("duckdb")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_bootstrap(tmp_path: Path) -> Path:
    metadata = tmp_path / "metadata.parquet"
    relationships = tmp_path / "relationships.parquet"
    connection = duckdb.connect()
    connection.execute(
        """
        COPY (
            SELECT * FROM (VALUES
                ('100', 'Giao kết hợp đồng lao động', '100/2020/NĐ-CP', 'Nghị định',
                 '01/01/2020', NULL, 'Toàn quốc', 'Quan hệ lao động'),
                ('200', 'Bảo hiểm thất nghiệp khi chấm dứt việc làm', '200/2021/NĐ-CP',
                 'Nghị định', '01/01/2021', NULL, 'Trung ương', 'Bảo hiểm thất nghiệp'),
                ('300', 'Bảo hiểm xã hội khi chấm dứt hợp đồng lao động', '300/2022/TT-BHXH',
                 'Thông tư', '01/01/2022', NULL, 'Toàn quốc', 'Bảo hiểm xã hội'),
                ('400', 'Dịch vụ việc làm và tiền lương', '400/2023/TT-BLĐTBXH', 'Thông tư',
                 '01/01/2023', NULL, 'Toàn quốc', 'Việc làm'),
                ('500', 'Chấm dứt hợp đồng lao động đã hết hiệu lực', '500/2010/NĐ-CP',
                 'Nghị định', '01/01/2010', '01/01/2015', 'Toàn quốc',
                 'Quan hệ lao động'),
                ('600', 'Văn bản chỉ được nối bởi quan hệ bootstrap', '600/2024/TT-BTP',
                 'Thông tư', '01/01/2024', NULL, 'Toàn quốc', 'Khác'),
                ('700', 'Giao kết hợp đồng lao động trong tương lai', '700/2027/TT-BTP',
                 'Thông tư', '01/01/2027', NULL, 'Toàn quốc', 'Quan hệ lao động'),
                ('800', 'Mất việc theo quy định mới', '800/2024/TT-BTP', 'Thông tư',
                 '01/01/2024', NULL, 'Toàn quốc', 'Mất việc'),
                ('810', 'Bảo hiểm xã hội', '810/2024/TT-BHXH', 'Thông tư',
                 '01/01/2024', NULL, 'Toàn quốc', 'Bảo hiểm xã hội')
            ) AS t(id, title, so_ky_hieu, loai_van_ban, ngay_ban_hanh,
                   ngay_het_hieu_luc, pham_vi, linh_vuc)
        ) TO ? (FORMAT PARQUET)
        """,
        [str(metadata)],
    )
    connection.execute(
        """
        COPY (
            SELECT * FROM (VALUES
                ('100', '600', 'Sửa đổi, bổ sung')
            ) AS t(doc_id, other_doc_id, relationship)
        ) TO ? (FORMAT PARQUET)
        """,
        [str(relationships)],
    )
    connection.close()

    revision = "a" * 40
    manifest = {
        "id": "fixture/bootstrap",
        "revision": revision,
        "files": [
            {
                "path": metadata.as_posix(),
                "bytes": metadata.stat().st_size,
                "sha256": _sha256(metadata),
            },
            {
                "path": relationships.as_posix(),
                "bytes": relationships.stat().st_size,
                "sha256": _sha256(relationships),
            },
        ],
    }
    manifest_path = tmp_path / "bootstrap.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    scope = {
        "schema_version": 2,
        "snapshot_cutoff": "2026-09-03",
        "timezone": "Asia/Ho_Chi_Minh",
        "evaluation_start": "2013-01-01",
        "bootstrap": {
            "manifest_path": manifest_path.as_posix(),
            "revision": revision,
            "metadata_path": metadata.as_posix(),
            "relationships_path": relationships.as_posix(),
        },
        "document_registry": [
            {
                "document_key": "45/2019/QH14",
                "source_id": "900",
                "domain_clusters": ["HDLD_LIFECYCLE"],
                "role": "official_record_with_fulltext",
            }
        ],
        "selection": {
            "document_types": ["Nghị định", "Thông tư"],
            "cluster_patterns": {
                "HDLD_LIFECYCLE": {
                    "field_pattern": "hợp đồng lao động|quan hệ lao động",
                    "title_pattern": (
                        "^(?!.*bảo hiểm (?:thất nghiệp|xã hội)).*"
                        "(?:giao kết|chấm dứt) hợp đồng lao động"
                    ),
                },
                "BHTN_TERMINATION": {
                    "field_pattern": "bảo hiểm thất nghiệp.*(chấm dứt|mất việc)",
                    "title_pattern": "bảo hiểm thất nghiệp.*(chấm dứt|mất việc)",
                },
                "BHXH_HDLD": {
                    "field_pattern": "bảo hiểm xã hội.*hợp đồng lao động",
                    "title_pattern": "bảo hiểm xã hội.*(chấm dứt|hợp đồng lao động)",
                },
            },
        },
        "sources": {
            "vbpl": {
                "source_url": "https://example.test/",
                "document_api_template": "https://example.test/doc/{document_id}",
                "access": "public_ungated",
                "license": "not_declared",
                "revision": revision,
                "limitations": ["Nguồn kiểm thử."],
                "allowed_hosts": ["example.test"],
            }
        },
        "static_artifacts": [],
    }
    scope_path = tmp_path / "scope.json"
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")
    return scope_path


def test_build_seed_catalog_uses_registry_and_cluster_specific_metadata(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    output_path = tmp_path / "seed.json"

    result = build_seed_catalog(scope_path, output_path)

    catalog = json.loads(output_path.read_text(encoding="utf-8"))
    artifacts = {item["source_id"]: item for item in catalog["artifacts"]}
    assert result == {
        "status": "BUILT",
        "output": output_path.as_posix(),
        "vbpl_documents": 5,
        "static_artifacts": 0,
        "artifacts": 5,
    }
    assert catalog["schema_version"] == 2
    assert catalog["catalog_stage"] == "SEED"
    assert catalog["catalog_lineage"] == {
        "scope_config_sha256": _sha256(scope_path),
        "parent_catalog_sha256": None,
        "verified_relation_queue_sha256": None,
    }
    assert list(artifacts) == ["100", "200", "300", "500", "900"]
    assert artifacts["100"]["domain_clusters"] == ["HDLD_LIFECYCLE"]
    assert artifacts["200"]["domain_clusters"] == ["BHTN_TERMINATION"]
    assert artifacts["300"]["domain_clusters"] == ["BHXH_HDLD"]
    assert artifacts["500"]["selection_reason"] == "scope_metadata"
    assert artifacts["900"]["selection_reason"] == "required_seed"
    assert all(item["catalog_stage"] == "SEED" for item in artifacts.values())
    assert all(item["selection_verification_status"] == "CANDIDATE" for item in artifacts.values())


def test_build_seed_catalog_links_required_fulltext_companion(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    scope["document_registry"][0]["fulltext_artifact_key"] = "vbpl-900-fulltext"
    scope["static_artifacts"] = [
        {
            "artifact_key": "vbpl-900-fulltext",
            "source": "vbpl",
            "source_id": "900-file",
            "document_key": "45/2019/QH14",
            "domain_clusters": ["HDLD_LIFECYCLE"],
            "role": "official_fulltext_attachment",
            "url": "https://example.test/900.pdf",
            "expected_media_types": ["application/pdf"],
            "expected_magic_hex": "255044462d",
            "min_bytes": 100,
        }
    ]
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")

    build_seed_catalog(scope_path, tmp_path / "seed.json")

    catalog = json.loads((tmp_path / "seed.json").read_text(encoding="utf-8"))
    artifacts = {item["artifact_key"]: item for item in catalog["artifacts"]}
    assert artifacts["vbpl-900-record"]["required_companion_artifact_key"] == "vbpl-900-fulltext"
    validate_catalog(catalog)


def test_discovery_retains_predecessors_and_writes_review_reasons(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    output = tmp_path / "seed.json"
    build_seed_catalog(scope_path, output)
    catalog = json.loads(output.read_text(encoding="utf-8"))
    assert "500" in {a["source_id"] for a in catalog["artifacts"]}
    report = json.loads(output.with_suffix(".discovery.json").read_text(encoding="utf-8"))
    decisions = {r["source_id"]: r for r in report["decisions"]}
    assert decisions["500"]["decision"] == "CANDIDATE"
    assert decisions["500"]["predates_evaluation"] is True
    assert decisions["700"]["reason"] == "AFTER_CUTOFF"
    assert decisions["600"]["reason"] == "NO_TOPIC_SIGNAL"
    assert sum(report["decision_counts"].values()) == report["metadata_rows"]


@pytest.mark.parametrize(
    "cluster,title",
    [
        ("HDLD_LIFECYCLE", "Bộ luật Lao động số 45/2019/QH14"),
        ("HDLD_LIFECYCLE", "Quy định chi tiết thi hành Bộ luật Lao động về hợp đồng lao động"),
        (
            "BHTN_TERMINATION",
            "Quy định chi tiết một số điều của Luật Việc làm về bảo hiểm thất nghiệp",
        ),
        ("BHTN_TERMINATION", "Luật Việc làm số 74/2025/QH15"),
        ("BHXH_HDLD", "Luật Bảo hiểm xã hội"),
        ("BHXH_HDLD", "Quy định chi tiết về bảo hiểm xã hội bắt buộc"),
    ],
)
def test_discovery_patterns_accept_official_topic_titles_without_case_facts(cluster, title):
    scope = json.loads(
        Path("configs/acquisition/labor_law_scope_2026-09-04.json").read_text(encoding="utf-8")
    )
    pattern = scope["selection"]["cluster_patterns"][cluster]["title_pattern"]
    assert re.search(pattern, title, re.IGNORECASE)


@pytest.mark.parametrize(
    "issued,scope,kind,key,decision,reason",
    [
        (None, "Trung ương", "Thông tư", "01/2020/TT-X", "REVIEW_REQUIRED", "UNKNOWN_ISSUE_DATE"),
        (
            "không rõ",
            "Trung ương",
            "Thông tư",
            "01/2020/TT-X",
            "REVIEW_REQUIRED",
            "UNKNOWN_ISSUE_DATE",
        ),
        ("01/01/2020", None, "Thông tư", "01/2020/TT-X", "REVIEW_REQUIRED", "UNKNOWN_SCOPE"),
        ("01/01/2020", "Trung ương", None, "01/2020/TT-X", "REVIEW_REQUIRED", "UNKNOWN_TYPE"),
        ("01/01/2020", "Trung ương", "Thông tư", None, "REVIEW_REQUIRED", "MISSING_IDENTITY"),
        ("01/01/2020", "Địa phương", "Thông tư", "01/2020/TT-X", "REJECTED", "LOCAL_SCOPE"),
        ("01/01/2020", "Trung ương", "Công văn", "01/2020/TT-X", "REJECTED", "UNSUPPORTED_TYPE"),
        ("01/01/2027", "Trung ương", "Thông tư", "01/2020/TT-X", "REJECTED", "AFTER_CUTOFF"),
    ],
)
def test_discovery_records_uncertainty_without_promoting_it(
    tmp_path, issued, scope, kind, key, decision, reason
):
    scope_path = _write_bootstrap(tmp_path)
    config = json.loads(scope_path.read_text(encoding="utf-8"))
    metadata_path = tmp_path / "review.parquet"
    connection = duckdb.connect()
    try:
        connection.execute(
            """
            CREATE TABLE review_metadata AS SELECT '820' AS id, 'Giao kết hợp đồng lao động' AS title,
                ?::VARCHAR AS ngay_ban_hanh, ?::VARCHAR AS pham_vi,
                ?::VARCHAR AS loai_van_ban, ?::VARCHAR AS so_ky_hieu,
                'Quan hệ lao động' AS linh_vuc
            """,
            [issued, scope, kind, key],
        )
        connection.execute("COPY review_metadata TO ? (FORMAT PARQUET)", [str(metadata_path)])
    finally:
        connection.close()
    manifest_path = Path(config["bootstrap"]["manifest_path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0] = {
        "path": str(metadata_path),
        "bytes": metadata_path.stat().st_size,
        "sha256": _sha256(metadata_path),
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    config["bootstrap"]["metadata_path"] = str(metadata_path)
    scope_path.write_text(json.dumps(config), encoding="utf-8")
    output = tmp_path / "seed.json"
    build_seed_catalog(scope_path, output)
    catalog = json.loads(output.read_text(encoding="utf-8"))
    assert "820" not in {a["source_id"] for a in catalog["artifacts"]}
    report = json.loads(output.with_suffix(".discovery.json").read_text(encoding="utf-8"))
    assert report["decisions"][0]["decision"] == decision
    assert report["decisions"][0]["reason"] == reason
    assert report["normative_gold_eligible"] is False
    assert catalog["discovery_report"]["sha256"] == _sha256(output.with_suffix(".discovery.json"))


def test_discovery_uses_exact_registry_reference_and_records_field_only_match(tmp_path):
    config = json.loads(_write_bootstrap(tmp_path).read_text(encoding="utf-8"))
    config["selection"]["cluster_patterns"]["BHTN_TERMINATION"]["field_pattern"] = (
        "bảo hiểm thất nghiệp"
    )
    metadata = tmp_path / "references.parquet"
    connection = duckdb.connect()
    try:
        connection.execute(
            """
            COPY (SELECT * FROM (VALUES
                ('1', 'Đính chính 45/2019/QH14', '01/2020/TT-X', 'Khác'),
                ('2', 'Đính chính 145/2019/QH14', '02/2020/TT-X', 'Khác'),
                ('3', 'Quy định hồ sơ hưởng', '03/2020/TT-X', 'Bảo hiểm thất nghiệp')
            ) AS t(id, title, so_ky_hieu, linh_vuc)
            CROSS JOIN (SELECT '01/01/2020' AS ngay_ban_hanh,
                'Trung ương' AS pham_vi, 'Thông tư' AS loai_van_ban)) TO ? (FORMAT PARQUET)
            """,
            [str(metadata)],
        )
    finally:
        connection.close()
    audit = []
    candidates = _metadata_candidates(config, metadata, audit=audit)
    assert [row["source_id"] for row in candidates] == ["1", "3"]
    assert audit[0]["reference_numbers"] == ["45/2019/QH14"]
    assert audit[0]["matched_fields"] == {"HDLD_LIFECYCLE": ["registry_reference"]}
    assert audit[1]["reason"] == "NO_TOPIC_SIGNAL"
    assert audit[2]["matched_fields"] == {"BHTN_TERMINATION": ["field"]}


def test_static_source_policy_merges_matching_discovery_but_rejects_conflicts(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    output = tmp_path / "seed.json"
    build_seed_catalog(scope_path, output)
    candidate = next(
        row for row in json.loads(output.read_text())["artifacts"] if row["source_id"] == "100"
    )
    config = json.loads(scope_path.read_text())
    config["static_artifacts"] = [
        candidate | {"min_bytes": 500, "role": "official_relation_target"}
    ]
    scope_path.write_text(json.dumps(config), encoding="utf-8")
    build_seed_catalog(scope_path, output)
    artifacts = json.loads(output.read_text())["artifacts"]
    assert len(artifacts) == 5
    merged = next(row for row in artifacts if row["source_id"] == "100")
    assert merged["min_bytes"] == 500
    assert merged["role"] == "official_relation_target"
    assert merged["selection_verification_status"] == "CANDIDATE"
    config["static_artifacts"][0]["document_key"] = "wrong-number"
    scope_path.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(CatalogBuildError, match="conflicting static artifact"):
        build_seed_catalog(scope_path, output)


def test_snapshot_scope_builds_moit_fallback_artifact(tmp_path):
    output_path = tmp_path / "seed.json"

    build_seed_catalog("configs/acquisition/labor_law_scope_2026-09-04.json", output_path)

    catalog = json.loads(output_path.read_text(encoding="utf-8"))
    fallback = next(
        item
        for item in catalog["artifacts"]
        if item["artifact_key"] == "moit-03-2007-tt-bldtbxh-doc"
    )
    assert fallback["source"] == "moit"
    assert fallback["document_key"] == "03/2007/TT-BLĐTBXH"
    assert fallback["expected_media_types"] == ["application/msword"]
    assert fallback["expected_magic_hex"] == "d0cf11e0a1b11ae1"
    assert fallback["expected_sha256"] == (
        "46b8f3c839f4eb6df89e178ca0170b1273f3b08033baab7df1b5f4068d1839f2"
    )
    validate_catalog(catalog)


@pytest.mark.parametrize("manifest_field", ["revision", "path", "bytes", "sha256"])
def test_build_seed_catalog_validates_bootstrap_before_query(tmp_path, monkeypatch, manifest_field):
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    manifest_path = Path(scope["bootstrap"]["manifest_path"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest_field == "revision":
        manifest["revision"] = "b" * 40
    elif manifest_field == "path":
        manifest["files"][0]["path"] = (tmp_path / "other.parquet").as_posix()
    elif manifest_field == "bytes":
        manifest["files"][0]["bytes"] += 1
    else:
        manifest["files"][0]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(
        "labor_law_rag.ingestion.catalog._connect_duckdb",
        lambda: pytest.fail("DuckDB không được truy vấn trước khi bootstrap hợp lệ"),
    )

    with pytest.raises(CatalogBuildError, match=manifest_field):
        build_seed_catalog(scope_path, tmp_path / "seed.json")


def test_build_seed_catalog_rejects_generic_cluster_pattern(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    scope["selection"]["cluster_patterns"]["HDLD_LIFECYCLE"]["field_pattern"] = "việc làm"
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(CatalogBuildError, match="generic"):
        build_seed_catalog(scope_path, tmp_path / "seed.json")


@pytest.mark.parametrize(
    ("cluster", "pattern", "source_id"),
    [
        ("BHTN_TERMINATION", "mất việc", "800"),
        ("BHXH_HDLD", "bảo hiểm xã hội", "810"),
        ("HDLD_LIFECYCLE", "bảo hiểm xã hội", "810"),
    ],
)
def test_build_seed_catalog_uses_config_without_a_hidden_second_regex_gate(
    tmp_path, cluster, pattern, source_id
):
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    scope["selection"]["cluster_patterns"][cluster] = {
        "field_pattern": pattern,
        "title_pattern": pattern,
    }
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")

    build_seed_catalog(scope_path, tmp_path / "seed.json")

    catalog = json.loads((tmp_path / "seed.json").read_text(encoding="utf-8"))
    artifact = next(item for item in catalog["artifacts"] if item["source_id"] == source_id)
    assert cluster in artifact["domain_clusters"]
    assert artifact["selection_verification_status"] == "CANDIDATE"
    assert artifact["role"] == "official_record_candidate"
    report = json.loads((tmp_path / "seed.discovery.json").read_text(encoding="utf-8"))
    decision = next(item for item in report["decisions"] if item["source_id"] == source_id)
    assert "title" in decision["matched_fields"][cluster]


def test_configured_nexus_defers_weak_topic_but_keeps_registry(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    for pattern in scope["selection"]["cluster_patterns"].values():
        pattern["nexus_pattern"] = "tín hiệu không có trong fixture"
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")
    build_seed_catalog(scope_path, tmp_path / "seed.json")
    report = json.loads((tmp_path / "seed.discovery.json").read_text(encoding="utf-8"))
    assert any(
        row["reason"] == "TOPIC_WITHOUT_DOMAIN_NEXUS" and row["decision"] == "REVIEW_REQUIRED"
        for row in report["decisions"]
    )
    catalog = json.loads((tmp_path / "seed.json").read_text(encoding="utf-8"))
    assert {row["source_id"] for row in scope["document_registry"]} <= {
        row["source_id"] for row in catalog["artifacts"]
    }


def test_build_seed_catalog_requires_ho_chi_minh_snapshot_timezone(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    scope["timezone"] = "UTC"
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(CatalogBuildError, match="timezone"):
        build_seed_catalog(scope_path, tmp_path / "seed.json")


def test_build_expanded_catalog_adds_only_verified_required_resolved_relations(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    seed_path = tmp_path / "seed.json"
    build_seed_catalog(scope_path, seed_path)
    relation = {
        "relation_id": "relation-1",
        "relation_type": "Sửa đổi, bổ sung",
        "source_document_key": "45/2019/QH14",
        "source_id": "900",
        "target_document_key": "10/2024/NĐ-CP",
        "target_source_id": "910",
        "domain_clusters": ["BOUNDARY"],
        "verification_status": "VERIFIED",
        "required_for_domain": True,
        "source_span": {
            "artifact_id": "artifact-900",
            "locator": "Điều 1",
            "text": "Sửa đổi Nghị định số 10/2024/NĐ-CP.",
        },
    }
    relations = [relation]
    for field, value in (
        ("verification_status", "CANDIDATE"),
        ("required_for_domain", False),
        ("target_source_id", ""),
        ("domain_clusters", ["OUT_OF_SCOPE"]),
    ):
        rejected = relation | {"relation_id": f"rejected-{field}", field: value}
        rejected["target_source_id"] = rejected.get("target_source_id") or "920"
        rejected["target_document_key"] = "20/2024/NĐ-CP"
        if field == "target_source_id":
            rejected["target_source_id"] = ""
        relations.append(rejected)
    relations.append(
        relation
        | {
            "relation_id": "rejected-span",
            "target_source_id": "930",
            "target_document_key": "30/2024/NĐ-CP",
            "source_span": relation["source_span"] | {"text": ""},
        }
    )
    relations.append(
        relation
        | {
            "relation_id": "rejected-source-outside-seed",
            "source_document_key": "999/2024/TT-BTP",
            "source_id": "999",
            "target_document_key": "40/2024/NĐ-CP",
            "target_source_id": "940",
        }
    )
    queue = {
        "schema_version": 1,
        "snapshot_cutoff": "2026-09-03",
        "source_catalog_sha256": _sha256(seed_path),
        "relations": relations,
    }
    queue_path = tmp_path / "relations.json"
    queue_path.write_text(json.dumps(queue, ensure_ascii=False), encoding="utf-8")
    output_path = tmp_path / "expanded.json"

    result = build_expanded_catalog(seed_path, queue_path, output_path)

    catalog = json.loads(output_path.read_text(encoding="utf-8"))
    artifacts = {item["source_id"]: item for item in catalog["artifacts"]}
    assert result["added_relation_artifacts"] == 1
    assert list(artifacts) == ["100", "200", "300", "500", "900", "910"]
    assert catalog["catalog_stage"] == "EXPANDED"
    assert catalog["catalog_lineage"] == {
        "scope_config_sha256": _sha256(scope_path),
        "parent_catalog_sha256": _sha256(seed_path),
        "verified_relation_queue_sha256": _sha256(queue_path),
    }
    assert artifacts["910"]["selection_reason"] == "verified_relation"
    assert artifacts["910"]["domain_clusters"] == ["BOUNDARY"]
    assert artifacts["910"]["url"] == "https://example.test/doc/910"
    assert all(item["catalog_stage"] == "EXPANDED" for item in artifacts.values())
    assert all(item["selection_verification_status"] == "VERIFIED" for item in artifacts.values())


def test_build_expanded_catalog_rejects_stale_relation_queue_catalog_hash(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    seed_path = tmp_path / "seed.json"
    build_seed_catalog(scope_path, seed_path)
    queue_path = tmp_path / "relations.json"
    queue_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "snapshot_cutoff": "2026-09-03",
                "source_catalog_sha256": "b" * 64,
                "relations": [],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CatalogBuildError, match="source_catalog_sha256"):
        build_expanded_catalog(seed_path, queue_path, tmp_path / "expanded.json")


def test_current_scope_keeps_bhxh_contribution_provisions_with_fund_names():
    config = json.loads(
        Path("configs/acquisition/labor_law_scope_2026-09-04.json").read_text(encoding="utf-8")
    )
    pattern = config["selection"]["cluster_patterns"]["BHXH_HDLD"]["title_pattern"]
    assert re.search(
        pattern,
        "Quy định đóng bảo hiểm xã hội của người sử dụng lao động vào quỹ ốm đau và thai sản",
        re.IGNORECASE,
    )
    assert re.search(
        pattern,
        "Quy định xử lý trốn đóng bảo hiểm xã hội của người sử dụng lao động",
        re.IGNORECASE,
    )


def test_build_expanded_catalog_rejects_invalid_seed_artifact_contract(tmp_path):
    scope_path = _write_bootstrap(tmp_path)
    seed_path = tmp_path / "seed.json"
    build_seed_catalog(scope_path, seed_path)
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    seed["artifacts"][0]["selection_verification_status"] = "VERIFIED"
    seed_path.write_text(json.dumps(seed), encoding="utf-8")
    queue_path = tmp_path / "relations.json"
    queue_path.write_text(
        json.dumps({"schema_version": 1, "snapshot_cutoff": "2026-09-03", "relations": []}),
        encoding="utf-8",
    )

    with pytest.raises(CatalogBuildError, match="seed catalog artifact"):
        build_expanded_catalog(seed_path, queue_path, tmp_path / "expanded.json")


def test_build_seed_catalog_filters_excluded_source_ids(tmp_path):
    """Kiểm tra loại trừ văn bản theo danh sách selection.excluded_source_ids."""
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    scope["selection"]["excluded_source_ids"] = ["100"]
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")
    output_path = tmp_path / "seed.json"

    result = build_seed_catalog(scope_path, output_path)

    catalog = json.loads(output_path.read_text(encoding="utf-8"))
    artifact_ids = {item["source_id"] for item in catalog["artifacts"]}
    assert "100" not in artifact_ids
    assert result["artifacts"] == 4

    discovery_path = tmp_path / "seed.discovery.json"
    discovery = json.loads(discovery_path.read_text(encoding="utf-8"))
    excluded_row = next(item for item in discovery["decisions"] if item["source_id"] == "100")
    assert excluded_row["decision"] == "REJECTED"
    assert excluded_row["reason"] == "EXCLUDED_SOURCE_ID"


def test_build_seed_catalog_rejects_invalid_excluded_source_ids_type(tmp_path):
    """Kiểm tra cấu hình excluded_source_ids sai kiểu dữ liệu."""
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    scope["selection"]["excluded_source_ids"] = [123]
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(
        CatalogBuildError, match="selection.excluded_source_ids must be a string array"
    ):
        build_seed_catalog(scope_path, tmp_path / "seed.json")


def test_build_seed_catalog_rejects_excluded_source_id_overlapping_registry(tmp_path):
    """Kiểm tra không cho phép loại trừ văn bản nằm trong registry bắt buộc."""
    scope_path = _write_bootstrap(tmp_path)
    scope = json.loads(scope_path.read_text(encoding="utf-8"))
    scope["selection"]["excluded_source_ids"] = ["900"]
    scope_path.write_text(json.dumps(scope, ensure_ascii=False), encoding="utf-8")

    with pytest.raises(
        CatalogBuildError, match="excluded_source_ids contains required seed registry id"
    ):
        build_seed_catalog(scope_path, tmp_path / "seed.json")


def test_catalog_writer_preserves_previous_bytes(tmp_path):
    output = tmp_path / "expanded.json"
    first = {"schema_version": 2, "catalog_stage": "EXPANDED", "version": 1}
    second = {"schema_version": 2, "catalog_stage": "EXPANDED", "version": 2}

    _write_catalog(output, first)
    first_bytes = output.read_bytes()
    _write_catalog(output, second)

    backups = list((tmp_path / ".history").glob("expanded.json.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == first_bytes
    assert json.loads(output.read_text(encoding="utf-8")) == second


def test_catalog_cli_requires_canonical_expanded_filename(tmp_path):
    with pytest.raises(SystemExit):
        catalog_main(
            [
                "expand",
                str(tmp_path / "seed.json"),
                str(tmp_path / "relations.json"),
                str(tmp_path / "expanded_available_v6.json"),
            ]
        )
