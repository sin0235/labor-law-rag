import hashlib
import json
from pathlib import Path

import pytest

from labor_law_rag.parsing.vbpl import ExtractionValidationError, extract_vbpl
from tests.integration.catalog_fixture import catalog_v2


def _fixture(tmp_path):
    cutoff = "2026-08-04"
    source = {
        "source_url": "https://vbpl.example.test/",
        "access": "public_ungated",
        "license": "not_declared",
        "revision": None,
        "limitations": ["Test source."],
        "allowed_hosts": ["vbpl.example.test"],
    }
    artifacts = []
    manifest_artifacts = []
    payloads = [
        {
            "id": "100",
            "docNum": " 45/2019/qh14 ",
            "title": "Bộ luật Lao động",
            "docType": {"name": "Bộ luật"},
            "agencyName": "Quốc hội",
            "issueDate": "2019-11-20T00:00:00",
            "publicDate": None,
            "effFrom": "2021-01-01T00:00:00",
            "effTo": None,
            "effStatus": {"name": "Còn hiệu lực"},
            "lang": "vi",
            "documentContent": {"content": "<p>Điều 1. Phạm vi điều chỉnh</p>"},
            "references": [
                {
                    "id": "relation-1",
                    "referenceType": 3,
                    "targetDocument": {
                        "id": "200",
                        "docNum": "10/2012/QH13",
                        "title": "Bộ luật Lao động cũ",
                    },
                    "referenceProvisions": None,
                    "isRootDocument": False,
                    "isConsolidatedDocument": None,
                }
            ],
            "documentRelatedList": [
                {
                    "id": "file-1",
                    "fileName": "signed.pdf",
                    "fileTitle": "",
                    "relatedType": "ORIGINAL",
                    "fileOrder": 1,
                }
            ],
        },
        {
            "id": "200",
            "docNum": "10/2012/QH13",
            "title": "Bộ luật Lao động cũ",
            "docType": {"name": "Bộ luật"},
            "organization": {"name": "Quốc hội"},
            "issueDate": "2012-06-18T00:00:00",
            "effFrom": "2013-05-01T00:00:00",
            "effTo": "2021-01-01T00:00:00",
            "effStatus": {"name": "Hết hiệu lực toàn bộ"},
            "lang": "vi",
            "documentContent": None,
            "references": [],
            "documentRelatedList": [],
        },
        {
            "id": "127767",
            "docNum": "03/2017/TT- BVHTTDL",
            "title": "Thông tư về an toàn, vệ sinh lao động",
            "docType": {"name": "Thông tư"},
            "agencyName": "Bộ Văn hóa, Thể thao và Du lịch",
            "issueDate": None,
            "effFrom": None,
            "effTo": None,
            "effStatus": {"name": "Còn hiệu lực"},
            "lang": "vi",
            "documentContent": {
                "content": (
                    "<p>Số: 03/2017/TT-BVHTTDL</p>"
                    "<p><em>Hà Nội, ngày 15 tháng 0</em><em>8 năm 2017</em></p>"
                )
            },
            "references": [],
            "documentRelatedList": [],
        },
    ]
    for index, data in enumerate(payloads):
        key = f"vbpl-{data['id']}-record"
        url = f"https://vbpl.example.test/api/doc/{data['id']}"
        raw_path = tmp_path / f"{key}.json"
        raw_path.write_text(json.dumps({"success": True, "data": data}), encoding="utf-8")
        artifacts.append(
            {
                "artifact_key": key,
                "source": "vbpl",
                "source_id": str(data["id"]),
                "document_key": data["docNum"].strip().upper(),
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": url,
                "expected_media_types": ["application/json"],
                "required_json_paths": ["success", "data.id", "data.title"],
            }
        )
        manifest_artifacts.append(
            {
                "artifact_id": f"artifact-{index}",
                "artifact_key": key,
                "source": "vbpl",
                "source_url": url,
                "retrieved_at": "2026-08-04T00:00:00+00:00",
                "storage_path": raw_path.as_posix(),
                "source_id": str(data["id"]),
                "document_key": data["docNum"].strip().upper(),
                "byte_size": raw_path.stat().st_size,
                "sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
                "validation": {"status": "PASSED"},
                "quality_status": "PASSED",
            }
        )

    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(
        json.dumps(
            catalog_v2(
                {
                    "schema_version": 2,
                    "snapshot_cutoff": cutoff,
                    "sources": {"vbpl": source},
                    "artifacts": artifacts,
                }
            )
        ),
        encoding="utf-8",
    )
    catalog_sha256 = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 3,
        "snapshot_cutoff": cutoff,
        "timezone": "Asia/Ho_Chi_Minh",
        "status": "SUCCEEDED",
        "active_catalog_sha256": catalog_sha256,
        "catalog_sha256": catalog_sha256,
        "processing_runs": [
            {
                "processing_run_id": "verified-run",
                "catalog_sha256": catalog_sha256,
                "status": "SUCCEEDED",
                "requested": len(payloads),
                "succeeded": len(payloads),
                "failed": 0,
                "skipped": 0,
            }
        ],
        "fetch_runs": [],
        "artifacts": manifest_artifacts,
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return catalog_path, manifest_path, manifest


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_extraction_hands_off_available_raw_after_targeted_partial_run(tmp_path):
    catalog, manifest_path, manifest = _fixture(tmp_path)
    manifest["artifacts"].pop()
    manifest["status"] = "PARTIAL"
    manifest["processing_runs"][-1].update(requested=1, succeeded=1)
    manifest_path.write_text(json.dumps(manifest))
    output = tmp_path / "extracted"
    run = extract_vbpl(catalog, manifest_path, output)
    assert run["status"] == "SUCCEEDED"
    assert run["collection_status"] == "PARTIAL"
    assert run["selected_artifacts"] == 2
    assert _jsonl(output / "collection_gaps.jsonl")[0]["artifact_key"] == "vbpl-127767-record"


def test_extraction_accepts_complete_raw_after_successful_subset_run(tmp_path):
    catalog, manifest_path, manifest = _fixture(tmp_path)
    manifest["processing_runs"][-1].update(requested=1, succeeded=1)
    manifest_path.write_text(json.dumps(manifest))
    assert extract_vbpl(catalog, manifest_path, tmp_path / "extracted")["selected_artifacts"] == 3


def test_extract_vbpl_preserves_assertion_provenance_and_raw_fulltext_status(tmp_path):
    catalog_path, manifest_path, _ = _fixture(tmp_path)
    output_dir = tmp_path / "interim"

    result = extract_vbpl(catalog_path, manifest_path, output_dir)

    documents = _jsonl(output_dir / "documents.jsonl")
    assertions = _jsonl(output_dir / "source_assertions.jsonl")
    relations = _jsonl(output_dir / "relation_assertions.jsonl")
    attachments = _jsonl(output_dir / "attachment_assertions.jsonl")
    assert result["status"] == "SUCCEEDED"
    assert result["counts"]["documents"] == 3
    assert documents[0]["number_normalized"] == "45/2019/QH14"
    assert documents[0]["issue_date"] == "2019-11-20"
    assert documents[0]["has_embedded_fulltext"] is True
    assert documents[1]["has_embedded_fulltext"] is False
    assert documents[2]["issue_date_raw"] is None
    assert documents[2]["issue_date"] == "2017-08-15"
    recovered_issue_date = next(
        item
        for item in assertions
        if item["subject_id"] == "vbpl:127767" and item["field"] == "issue_date"
    )
    assert recovered_issue_date["artifact_locator"] == "$.data.documentContent.content"
    assert recovered_issue_date["raw_value"] == (
        "<p>Số: 03/2017/TT-BVHTTDL</p><p><em>Hà Nội, ngày 15 tháng 0</em><em>8 năm 2017</em></p>"
    )
    assert {item["artifact_id"] for item in assertions} == {
        "artifact-0",
        "artifact-1",
        "artifact-2",
    }
    assert relations[0]["source_subject_id"] == "vbpl:100"
    assert relations[0]["target_subject_id"] == "vbpl:200"
    assert relations[0]["verification_status"] == "SOURCE_ASSERTION"
    assert attachments[0]["file_name_raw"] == "signed.pdf"
    assert json.loads((output_dir / "run.json").read_text())["output_sha256"]


def test_extract_vbpl_accepts_valid_records_from_a_partial_processing_run(tmp_path):
    catalog_path, manifest_path, manifest = _fixture(tmp_path)
    manifest["processing_runs"][-1]["status"] = "PARTIAL"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    assert (
        extract_vbpl(catalog_path, manifest_path, tmp_path / "interim")["selected_artifacts"] == 3
    )


@pytest.mark.parametrize(
    "document_content",
    [
        {
            "content": "<!DOCTYPE html><html><head><title>API shell</title></head><body></body></html>"
        },
        ["invalid content shape"],
    ],
)
def test_extract_vbpl_rejects_empty_html_shell_as_embedded_fulltext(tmp_path, document_content):
    catalog_path, manifest_path, manifest = _fixture(tmp_path)
    raw_path = Path(manifest["artifacts"][0]["storage_path"])
    payload = json.loads(raw_path.read_text(encoding="utf-8"))
    payload["data"]["documentContent"] = document_content
    raw_path.write_text(json.dumps(payload), encoding="utf-8")
    manifest["artifacts"][0]["byte_size"] = raw_path.stat().st_size
    manifest["artifacts"][0]["sha256"] = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    extract_vbpl(catalog_path, manifest_path, tmp_path / "interim")

    documents = _jsonl(tmp_path / "interim" / "documents.jsonl")
    document = next(item for item in documents if item["document_candidate_id"] == "vbpl:100")
    assert document["has_embedded_fulltext"] is False
    assert document["content_sha256"] is None
    assert document["content_locator"] is None


@pytest.mark.parametrize("failure", ["checksum", "byte_size", "source_id", "success"])
def test_extract_vbpl_revalidates_input_before_replacing_outputs(tmp_path, failure):
    catalog, manifest_path, manifest = _fixture(tmp_path)
    output = tmp_path / "interim"
    extract_vbpl(catalog, manifest_path, output)
    before = {path.name: path.read_bytes() for path in output.iterdir()}
    record = manifest["artifacts"][0]
    raw_path = Path(record["storage_path"])
    if failure in {"source_id", "success"}:
        payload = json.loads(raw_path.read_text())
        if failure == "source_id":
            payload["data"]["id"] = "999"
        else:
            payload["success"] = False
        raw_path.write_text(json.dumps(payload), encoding="utf-8")
        record["sha256"] = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        record["byte_size"] = raw_path.stat().st_size
    elif failure == "checksum":
        record["sha256"] = "0" * 64
    else:
        record["byte_size"] += 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ExtractionValidationError):
        extract_vbpl(catalog, manifest_path, output)
    assert {path.name: path.read_bytes() for path in output.iterdir()} == before
