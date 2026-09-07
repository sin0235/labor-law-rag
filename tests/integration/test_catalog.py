import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.ingestion.acquire import validate_catalog
from labor_law_rag.ingestion.catalog import (
    CatalogBuildError,
    build_expanded_catalog,
    build_seed_catalog,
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
        "vbpl_documents": 4,
        "static_artifacts": 0,
        "artifacts": 4,
    }
    assert catalog["schema_version"] == 2
    assert catalog["catalog_stage"] == "SEED"
    assert catalog["catalog_lineage"] == {
        "scope_config_sha256": _sha256(scope_path),
        "parent_catalog_sha256": None,
        "verified_relation_queue_sha256": None,
    }
    assert list(artifacts) == ["100", "200", "300", "900"]
    assert artifacts["100"]["domain_clusters"] == ["HDLD_LIFECYCLE"]
    assert artifacts["200"]["domain_clusters"] == ["BHTN_TERMINATION"]
    assert artifacts["300"]["domain_clusters"] == ["BHXH_HDLD"]
    assert "500" not in artifacts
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
def test_build_seed_catalog_enforces_mandatory_cluster_signals(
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
    assert source_id not in {item["source_id"] for item in catalog["artifacts"]}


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
        "relations": relations,
    }
    queue_path = tmp_path / "relations.json"
    queue_path.write_text(json.dumps(queue, ensure_ascii=False), encoding="utf-8")
    output_path = tmp_path / "expanded.json"

    result = build_expanded_catalog(seed_path, queue_path, output_path)

    catalog = json.loads(output_path.read_text(encoding="utf-8"))
    artifacts = {item["source_id"]: item for item in catalog["artifacts"]}
    assert result["added_relation_artifacts"] == 1
    assert list(artifacts) == ["100", "200", "300", "900", "910"]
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
