import json

import pytest

from labor_law_rag.ingestion.catalog import build_catalog

duckdb = pytest.importorskip("duckdb")


def test_build_catalog_selects_scope_seeds_and_bidirectional_relation_closure(tmp_path):
    metadata = tmp_path / "metadata.parquet"
    relationships = tmp_path / "relationships.parquet"
    connection = duckdb.connect()
    connection.execute(
        """
        COPY (
            SELECT * FROM (VALUES
                ('1', 'Luật lõi', '1/QH', 'Luật', '01/01/2020', '01/01/2020', NULL,
                 'Trung ương', 'Việc làm'),
                ('2', 'Một hop chiều đi', '2/QH', 'Luật', '01/01/2021', '01/01/2021', NULL,
                 'Trung ương', 'Chưa phân loại'),
                ('3', 'Seed bắt buộc', '3/QH', 'Luật', '01/01/2022', '01/01/2022', NULL,
                 'Địa phương', 'Chưa phân loại'),
                ('4', 'Văn bản căn cứ không kéo vào', '4/QH', 'Luật', '01/01/2020',
                 '01/01/2020', NULL,
                 'Trung ương', 'Chưa phân loại'),
                ('5', 'Văn bản địa phương', '5/QĐ', 'Quyết định', '01/01/2020',
                 '01/01/2020', NULL, 'Địa phương', 'Việc làm'),
                ('6', 'Hai hop chiều đi', '6/QH', 'Luật', '01/01/2022', '01/01/2022', NULL,
                 'Trung ương', 'Chưa phân loại'),
                ('7', 'Một hop chiều đến', '7/QH', 'Luật', '01/01/2023', '01/01/2023', NULL,
                 'Trung ương', 'Chưa phân loại'),
                ('8', 'Văn bản hiệu lực sau cutoff', '8/QH', 'Luật', '15/07/2026',
                 '10/09/2026', NULL, 'Trung ương', 'Việc làm'),
                ('9', 'Hai hop chiều đến', '9/QH', 'Luật', '01/01/2024', '01/01/2024', NULL,
                 'Trung ương', 'Chưa phân loại'),
                ('10', 'Phạm vi toàn quốc', '10/TT', 'Thông tư', '01/01/2025',
                 '01/01/2025', NULL, 'Toàn quốc', 'Việc làm'),
                ('11', 'Candidate metadata lỗi', '11/QH', 'Luật', '01/01/2025',
                 '01/01/2025', NULL, 'Địa phương', 'Chưa phân loại'),
                ('12', 'API không còn bản ghi', '12/TT', 'Thông tư', '01/01/2025',
                 '01/01/2025', NULL, 'Toàn quốc', 'Việc làm'),
                ('13', 'Ngày ban hành không xác định', '13/QH', 'Luật', 'không rõ',
                 '01/01/2025', NULL, 'Toàn quốc', 'Việc làm')
            ) AS t(id, title, so_ky_hieu, loai_van_ban, ngay_ban_hanh,
                   ngay_hieu_luc, ngay_het_hieu_luc, pham_vi, linh_vuc)
        ) TO ? (FORMAT PARQUET)
        """,
        [str(metadata)],
    )
    connection.execute(
        """
        COPY (
            SELECT * FROM (VALUES
                ('1', '2', 'Sửa đổi, bổ sung'),
                ('2', '6', 'Sửa đổi, bổ sung'),
                ('7', '1', 'Sửa đổi, bổ sung'),
                ('9', '7', 'Sửa đổi, bổ sung'),
                ('1', '4', 'Căn cứ')
            ) AS t(doc_id, other_doc_id, relationship)
        ) TO ? (FORMAT PARQUET)
        """,
        [str(relationships)],
    )
    scope = {
        "schema_version": 1,
        "snapshot_cutoff": "2026-08-04",
        "evaluation_start": "2013-01-01",
        "bootstrap": {
            "metadata_path": str(metadata),
            "relationships_path": str(relationships),
        },
        "selection": {
            "seed_ids": ["3"],
            "candidate_seed_ids": ["11"],
            "vbpl_api_unavailable_ids": ["12"],
            "document_types": ["Luật", "Quyết định", "Thông tư"],
            "field_pattern": "việc làm",
            "title_pattern": "không khớp",
            "relation_types": ["Sửa đổi, bổ sung"],
        },
        "sources": {
            "vbpl": {
                "source_url": "https://example.test/",
                "document_api_template": "https://example.test/{document_id}",
                "access": "test",
                "license": "test",
                "revision": None,
                "limitations": [],
                "allowed_hosts": ["example.test"],
            }
        },
        "static_artifacts": [],
    }
    scope_path = tmp_path / "scope.json"
    output_path = tmp_path / "catalog.json"
    scope_path.write_text(json.dumps(scope), encoding="utf-8")

    result = build_catalog(scope_path, output_path)
    catalog = json.loads(output_path.read_text(encoding="utf-8"))

    artifacts = {item["artifact_key"]: item for item in catalog["artifacts"]}
    assert artifacts["vbpl-8-record"]["selection_reason"] == "scope_metadata"
    assert artifacts["vbpl-8-record"]["selection_verification_status"] == "CANDIDATE"
    assert catalog["selection_provenance"]["verification_status"] == "CANDIDATE_ONLY"
    assert catalog["selection_provenance"]["normative_gold_eligible"] is False
    assert result["vbpl_documents"] == 9
    assert list(artifacts) == [
        "vbpl-1-record",
        "vbpl-2-record",
        "vbpl-3-record",
        "vbpl-6-record",
        "vbpl-7-record",
        "vbpl-8-record",
        "vbpl-9-record",
        "vbpl-10-record",
        "vbpl-11-record",
    ]
    for artifact_key in ("vbpl-2-record", "vbpl-6-record", "vbpl-7-record", "vbpl-9-record"):
        assert artifacts[artifact_key]["selection_reason"] == "relation_candidate"
    assert artifacts["vbpl-3-record"]["selection_reason"] == "required_seed"
    assert artifacts["vbpl-11-record"]["selection_reason"] == "candidate_seed"
