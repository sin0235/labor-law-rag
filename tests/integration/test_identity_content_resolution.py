import hashlib
import json
from pathlib import Path

from labor_law_rag.parsing.identity import resolve_identity
from labor_law_rag.parsing.source_text import visible_html_text
from tests.integration.catalog_fixture import catalog_v2


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _write_jsonl(path: Path, values: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(value, ensure_ascii=False) + "\n" for value in values),
        encoding="utf-8",
    )


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _run_identity(
    tmp_path: Path,
    candidates: list[tuple[str, str]],
    number: str,
    *,
    document_type: str = "Nghị định",
    issue_date: str = "2016-03-31",
    write_manifest: bool = True,
    manifest_relative_path: str = (
        "data/manifests/expand/collection_2026-10-11/official_sources_2026-09-04.json"
    ),
    decoy_manifest_catalog_sha256: str | None = None,
    manifest_hash_override: str | None = None,
) -> Path:
    data_dir = tmp_path / "data"
    catalog_path = data_dir / "interim/expand/2026-09-04/catalog/expanded.json"
    extraction_dir = data_dir / "interim/expand/2026-09-04/vbpl"
    manifest_path = tmp_path / manifest_relative_path
    catalog = {
        "snapshot_cutoff": "2026-09-04",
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
        "artifacts": [],
    }
    documents = []
    manifest_records = []
    for external_id, content in candidates:
        artifact_id = f"artifact-{external_id}"
        artifact_key = f"vbpl-{external_id}-record"
        url = f"https://vbpl.example.test/{external_id}"
        storage_path = f"data/raw/vbpl/2026-09-04/{external_id}.json"
        content_bytes = content.encode("utf-8")
        payload = {
            "success": True,
            "statusCode": 200,
            "data": {
                "id": external_id,
                "docNum": number,
                "title": "Văn bản kiểm thử",
                "docType": {"name": document_type},
                "agencyName": "Chính phủ",
                "issueDate": issue_date,
                "documentContent": {"content": content},
            },
        }
        raw_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        (tmp_path / storage_path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / storage_path).write_bytes(raw_bytes)
        documents.append(
            {
                "document_candidate_id": f"vbpl:{external_id}",
                "source": "vbpl",
                "external_id": external_id,
                "artifact_id": artifact_id,
                "artifact_locator": "$.data",
                "number_raw": number,
                "number_normalized": number,
                "title": "Văn bản kiểm thử",
                "type_raw": document_type,
                "issuer_name_raw": "Chính phủ",
                "issue_date": issue_date,
                "has_embedded_fulltext": True,
                "content_sha256": hashlib.sha256(content_bytes).hexdigest(),
                "content_locator": "$.data.documentContent.content",
                "content_text_sha256": hashlib.sha256(
                    visible_html_text(content).encode("utf-8")
                ).hexdigest(),
            }
        )
        catalog["artifacts"].append(
            {
                "artifact_key": artifact_key,
                "source": "vbpl",
                "source_id": external_id,
                "url": url,
                "document_key": number,
            }
        )
        manifest_records.append(
            {
                "artifact_id": artifact_id,
                "artifact_key": artifact_key,
                "source": "vbpl",
                "source_id": external_id,
                "source_url": url,
                "locator": url,
                "storage_path": storage_path,
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "byte_size": len(raw_bytes),
                "quality_status": "PASSED",
                "validation": {"status": "PASSED"},
            }
        )

    _write_json(catalog_path, catalog_v2(catalog))
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    document_path = extraction_dir / "documents.jsonl"
    _write_jsonl(document_path, documents)
    if write_manifest:
        _write_json(
            manifest_path,
            {
                "snapshot_cutoff": "2026-09-04",
                "catalog_sha256": catalog_sha256,
                "artifacts": manifest_records,
            },
        )
    if decoy_manifest_catalog_sha256 is not None:
        _write_json(
            data_dir / "manifests/expand/collection_2026-10-11/official_sources_2026-09-04.json",
            {
                "snapshot_cutoff": "2026-09-04",
                "catalog_sha256": decoy_manifest_catalog_sha256,
                "artifacts": manifest_records,
            },
        )
    run = {
        "status": "SUCCEEDED",
        "catalog_sha256": catalog_sha256,
        "extraction_run_id": "extract-test",
        "output_sha256": {
            "documents.jsonl": hashlib.sha256(document_path.read_bytes()).hexdigest()
        },
    }
    if write_manifest:
        run["manifest_path"] = manifest_relative_path
        run["manifest_sha256"] = (
            manifest_hash_override or hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        )
    _write_json(
        extraction_dir / "run.json",
        run,
    )
    output_dir = tmp_path / "identity"
    resolve_identity(catalog_path, extraction_dir, output_dir)
    return output_dir


def test_identity_proves_header_and_signature_variants_equivalent(tmp_path):
    body = (
        "NGHỊ ĐỊNH Quy định việc thực hiện thanh tra. Điều 1. Phạm vi. "
        "Căn cứ Luật Tổ chức Chính phủ. "
        "Điều 10. Tổ chức thi hành. Nghị định này./."
    )
    header = (
        "CHÍNH PHỦ CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM Độc lập – Tự do – Hạnh phúc "
        "Số: 21/2016/NĐ-CP Hà Nội, ngày 31 tháng 3 năm 2016 "
    )
    footer = " TM. CHÍNH PHỦ THỦ TƯỚNG (Đã ký) Nguyễn Tấn Dũng"
    signed_body = body.replace("Nghị định này./.", "Nghị định này./")
    output = _run_identity(
        tmp_path,
        [
            ("100197", f"<p>{body.replace('Căn cứ Luật', '_______ Căn cứ Luật')}</p>"),
            ("117674", f"<p>{header}{signed_body}{footer}</p>"),
        ],
        "21/2016/NĐ-CP",
    )

    documents = {row["external_id"]: row for row in _jsonl(output / "documents.jsonl")}
    aliases = _jsonl(output / "external_aliases.jsonl")
    proof = documents["100197"]["content_identity_proof"]
    assert documents["100197"]["content_identity_status"] == "VERIFIED_EQUIVALENT_SOURCE_CONTENT"
    assert documents["117674"]["content_identity_status"] == "VERIFIED_EQUIVALENT_SOURCE_CONTENT"
    assert documents["100197"]["document_id"] == documents["117674"]["document_id"]
    assert documents["117674"]["is_canonical"] is True
    assert proof["equivalent"] is True
    assert proof["normalized_text_sha256"]["100197"] == proof["normalized_text_sha256"]["117674"]
    assert {alias["external_id"] for alias in aliases} == {"100197", "117674"}
    assert {alias["entity_id"] for alias in aliases} == {documents["100197"]["document_id"]}


def test_identity_keeps_a_substantive_reference_difference_unresolved(tmp_path):
    common = "THÔNG TƯ Điều 3. Báo cáo theo hướng dẫn tại Nghị định số 44/2019/"
    output = _run_identity(
        tmp_path,
        [("135964", common + "NĐ-CP."), ("180537", common + "QĐ-CP.")],
        "10/2019/TT-BLĐTBXH",
        document_type="Thông tư",
        issue_date="2019-06-28",
    )

    documents = {row["external_id"]: row for row in _jsonl(output / "documents.jsonl")}
    proof = documents["135964"]["content_identity_proof"]
    assert documents["135964"]["content_identity_status"] == "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
    assert documents["180537"]["content_identity_status"] == "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
    assert proof["equivalent"] is False
    assert proof["normalized_text_sha256"]["135964"] != proof["normalized_text_sha256"]["180537"]
    assert all(record["raw_artifact_verified"] for record in proof["source_records"])


def test_identity_normalizes_clause_boundary_punctuation_and_layout(tmp_path):
    common = "Thông tư số 41/2019/TT-BLĐTBXH Điều 4. Hiệu lực từ ngày 15 tháng 02 năm 2020"
    output = _run_identity(
        tmp_path,
        [
            ("142644", common + " 2. Trong quá trình thực hiện."),
            ("180536", common + ". 2. Trong quá trình thực hiện."),
        ],
        "41/2019/TT-BLĐTBXH",
        document_type="Thông tư",
        issue_date="2019-12-30",
    )

    documents = {row["external_id"]: row for row in _jsonl(output / "documents.jsonl")}
    assert {document["content_identity_status"] for document in documents.values()} == {
        "VERIFIED_EQUIVALENT_SOURCE_CONTENT"
    }


def test_identity_prefers_verified_complete_text_over_its_truncated_prefix(tmp_path):
    full = "NGHỊ ĐỊNH Điều 1. Phạm vi. Điều 2. Trách nhiệm. Nghị định này./."
    truncated = full[: full.index(" Điều 2.")]
    output = _run_identity(
        tmp_path,
        [("100", full), ("200", truncated)],
        "21/2016/NĐ-CP",
    )

    documents = {row["external_id"]: row for row in _jsonl(output / "documents.jsonl")}
    assert documents["100"]["is_canonical"] is True
    assert documents["200"]["is_canonical"] is False
    assert documents["100"]["content_identity_status"] == "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
    proof = documents["100"]["content_identity_proof"]
    assert proof["canonical_candidate_id"] == "vbpl:100"
    assert proof["canonical_basis"] == "PROVEN_COMPLETE_TEXT_OVER_PREFIX"


def test_identity_does_not_equate_matching_extraction_hashes_without_raw_manifest(tmp_path):
    content = "Nghị định Điều 1. Nội dung. Nghị định này./."
    output = _run_identity(
        tmp_path,
        [("100", content), ("200", content)],
        "21/2016/NĐ-CP",
        write_manifest=False,
    )

    documents = {row["external_id"]: row for row in _jsonl(output / "documents.jsonl")}
    proof = documents["100"]["content_identity_proof"]
    assert documents["100"]["content_identity_status"] == "MULTIPLE_SOURCE_CONTENTS_UNRESOLVED"
    assert proof["comparison_status"] == "INSUFFICIENT_VERIFIED_SOURCE_TEXT"
    assert proof["equivalent"] is False
    assert not any(record["raw_artifact_verified"] for record in proof["source_records"])


def test_identity_uses_manifest_bound_to_extraction_run_over_stale_collection_manifest(tmp_path):
    content = "Nghị định Điều 1. Nội dung. Nghị định này./."
    selected_manifest = (
        "data/manifests/expand/step2_completion_2026-10-11/official_sources_2026-09-04.json"
    )
    output = _run_identity(
        tmp_path,
        [("100", content), ("200", content)],
        "21/2016/NĐ-CP",
        manifest_relative_path=selected_manifest,
        decoy_manifest_catalog_sha256="f" * 64,
    )

    documents = {row["external_id"]: row for row in _jsonl(output / "documents.jsonl")}
    proof = documents["100"]["content_identity_proof"]
    assert proof["comparison_status"] == "VERIFIED_EQUIVALENT"
    assert all(
        document["content_identity_status"] == "VERIFIED_EQUIVALENT_SOURCE_CONTENT"
        for document in documents.values()
    )
    assert {record["manifest_path"] for record in proof["source_records"]} == {selected_manifest}
    assert {record["manifest_sha256"] for record in proof["source_records"]} == {
        hashlib.sha256((tmp_path / selected_manifest).read_bytes()).hexdigest()
    }
    assert all(record["raw_artifact_verified"] for record in proof["source_records"])
    assert not any(
        "MANIFEST_CATALOG_HASH_MISMATCH" in record["verification_errors"]
        for record in proof["source_records"]
    )


def test_identity_fails_closed_when_extraction_manifest_hash_does_not_match(tmp_path):
    content = "Nghị định Điều 1. Nội dung. Nghị định này./."
    selected_manifest = (
        "data/manifests/expand/step2_completion_2026-10-11/official_sources_2026-09-04.json"
    )
    output = _run_identity(
        tmp_path,
        [("100", content), ("200", content)],
        "21/2016/NĐ-CP",
        manifest_relative_path=selected_manifest,
        decoy_manifest_catalog_sha256="f" * 64,
        manifest_hash_override="0" * 64,
    )

    documents = {row["external_id"]: row for row in _jsonl(output / "documents.jsonl")}
    proof = documents["100"]["content_identity_proof"]
    assert proof["comparison_status"] == "INSUFFICIENT_VERIFIED_SOURCE_TEXT"
    assert proof["equivalent"] is False
    assert not any(record["raw_artifact_verified"] for record in proof["source_records"])
    assert all(
        "SOURCE_MANIFEST_RECORD_NOT_FOUND" in record["verification_errors"]
        and "MANIFEST_CATALOG_HASH_MISMATCH" not in record["verification_errors"]
        for record in proof["source_records"]
    )
