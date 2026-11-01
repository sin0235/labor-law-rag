"""Kiểm tra API đọc corpus không suy diễn hiệu lực hoặc lộ đường dẫn."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient


def make_pointer(tmp_path):
    corpus = tmp_path / "expand" / "offline"
    files = {
        "catalog/expanded.json": [{"artifacts": []}],
        "identity/documents.jsonl": [
            {
                "document_id": "d1",
                "artifact_id": "a1",
                "title": "Bộ luật Lao động",
                "number_normalized": "45/2019/QH14",
                "type_raw": "Bộ luật",
                "issuer_name_raw": "Quốc hội",
                "issue_date": "2019-11-20",
                "is_canonical": True,
                "effectivity_status_raw": "Còn hiệu lực",
                "identity_status": "CONFLICT",
            },
            {
                "document_id": "d1",
                "artifact_id": "a2",
                "title": "Tên nguồn khác",
                "number_normalized": "45/2019/QH14",
                "is_canonical": False,
            },
            {
                "document_id": "d2",
                "artifact_id": "a3",
                "title": "Dẫn chiếu 45/2019/QH14",
                "number_normalized": "01/2025",
                "issue_date": "2025-01-01",
            },
        ],
        "reconstruction/provision_identities.jsonl": [
            {
                "provision_id": "p1",
                "document_id": "d1",
                "parent_id": None,
                "node_type": "ARTICLE",
                "heading_text": "Điều 1",
                "display_order": 1,
            },
        ],
        "reconstruction/provision_versions.jsonl": [
            {
                "version_id": "v1",
                "provision_id": "p1",
                "artifact_id": "a1",
                "source_content_sha256": "source-hash",
                "text_normalized": "Quy định về hợp đồng lao động",
                "verification_status": "CANDIDATE",
                "version_kind": "SOURCE_SNAPSHOT_CANDIDATE",
                "artifact_locator": "$.article",
            },
        ],
        "logical_units/logical_retrieval_units.jsonl": [
            {
                "source_entity_id": "v1",
                "provenance": {
                    "artifact_id": "a1",
                    "official_source_url": "https://vbpl.vn/doc",
                    "storage_path": "/private/raw",
                },
                "source_content_verification": {"status": "SOURCE_CONTENT_VERIFIED"},
            },
        ],
        "reconstruction/effectivity_intervals.jsonl": [
            {
                "version_id": "v1",
                "valid_from": "2021-01-01",
                "valid_to": None,
                "end_bound_state": "UNKNOWN",
                "verification_status": "PARTIAL",
            },
        ],
        "reconstruction/relations.jsonl": [
            {
                "relation_id": "r1",
                "source_entity_id": "d1",
                "target_entity_id": "d1",
                "relation_type": "REFERENCES",
                "verification_status": "CANDIDATE",
            },
            {
                "relation_id": "r2",
                "source_entity_id": "d2",
                "target_entity_id": "d1",
                "relation_type": "REFERENCES",
                "verification_status": "CANDIDATE",
            },
        ],
        "domain_boundary/domain_temporal_effectivity_intervals.jsonl": [],
        "domain_boundary/domain_temporal_provision_versions.jsonl": [],
        "relation_intervals/normative_domain_relations.jsonl": [],
    }
    manifest = {"namespace": "expand", "snapshot_cutoff": "2026-09-04", "files": {}}
    for name, rows in files.items():
        path = corpus / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
        path.write_bytes(data)
        manifest["files"][name] = {"sha256": hashlib.sha256(data).hexdigest()}
    data = json.dumps(manifest).encode()
    (corpus / "manifest.json").write_bytes(data)
    pointer = tmp_path / "pointer.json"
    pointer.write_text(
        json.dumps(
            {
                "namespace": "expand",
                "corpus_dir": str(corpus),
                "corpus_manifest_sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    )
    return pointer


def browser(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    return CorpusBrowser.from_pointer(make_pointer(tmp_path))


def replace_records(pointer, name, records):
    corpus = pointer.parent / "expand" / "offline"
    data = "".join(json.dumps(row) + "\n" for row in records).encode()
    (corpus / name).write_bytes(data)
    manifest = json.loads((corpus / "manifest.json").read_text())
    manifest["files"][name]["sha256"] = hashlib.sha256(data).hexdigest()
    data = json.dumps(manifest).encode()
    (corpus / "manifest.json").write_bytes(data)
    value = json.loads(pointer.read_text())
    value["corpus_manifest_sha256"] = hashlib.sha256(data).hexdigest()
    pointer.write_text(json.dumps(value))


def test_exploration_preserves_identity_unknown_and_provenance(tmp_path):
    value = browser(tmp_path)
    result = value.catalog(q="hop dong", kind="Bộ luật", year="2019")
    assert result["total"] == 1
    assert result["documents"][0]["identity_status"] == "CONFLICT"
    assert len(value.document("d1")["document"]["aliases"]) == 2
    detail = value.provision("p1")
    assert detail["versions"][0]["verification_status"] == "CANDIDATE"
    assert detail["versions"][0]["artifact_id"] == "a1"
    assert detail["versions"][0]["source_content_sha256"] == "source-hash"
    assert detail["versions"][0]["intervals"][0]["end_bound_state"] == "UNKNOWN"
    assert detail["versions"][0]["intervals"][0]["valid_to"] is None
    assert detail["relations"][0]["relation_type"] == "REFERENCES"
    assert "/private" not in json.dumps(detail)
    assert value.summary()["qa_available"] is False
    with pytest.raises(KeyError):
        value.document("../../private")


def test_exact_number_precedes_newer_documents_that_reference_it(tmp_path):
    result = browser(tmp_path).catalog(q="45/2019/QH14")
    assert result["total"] == 2
    assert result["documents"][0]["document_id"] == "d1"


def test_relations_preserve_incoming_direction_and_page_bounds(tmp_path):
    value = browser(tmp_path)
    detail = value.provision("p1", page_size=1, page=2)
    incoming = detail["relations"][0]
    assert incoming["source_document_id"] == "d2"
    assert incoming["target_document_id"] == "d1"
    assert incoming["direction"] == "INCOMING"
    assert detail["relations_total"] == 2


def test_qa_catalog_must_match_retriever_lineage(tmp_path):
    from labor_law_rag.api.service import QAService

    value = browser(tmp_path)
    c1 = SimpleNamespace(
        snapshot_cutoff="2026-09-04",
        index_input_hashes={"logical_retrieval_units_sha256": "different"},
    )
    b0 = SimpleNamespace(snapshot_cutoff="2026-09-04", index_input_hashes={})
    pipelines = {
        key: SimpleNamespace(retriever=retriever) for key, retriever in (("b0", b0), ("c1", c1))
    }
    with pytest.raises(ValueError, match="lineage"):
        QAService(pipelines, catalog=value)
    c1.index_input_hashes["logical_retrieval_units_sha256"] = value.input_hashes[
        "logical_units/logical_retrieval_units.jsonl"
    ]
    b0.index_input_hashes["catalog_sha256"] = value.input_hashes["catalog/expanded.json"]
    assert QAService(pipelines, catalog=value).catalog is value
    c1.snapshot_cutoff = "2025-01-01"
    with pytest.raises(ValueError, match="lineage"):
        QAService(pipelines, catalog=value)


def test_rejects_wrong_artifact_binding(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    replace_records(
        pointer,
        "logical_units/logical_retrieval_units.jsonl",
        [
            {
                "source_entity_id": "v1",
                "provenance": {
                    "artifact_id": "wrong",
                    "official_source_url": "https://vbpl.vn/wrong",
                },
            },
        ],
    )
    with pytest.raises(ValueError, match="artifact"):
        CorpusBrowser.from_pointer(pointer)


def test_rejects_cross_layer_provision_binding(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    replace_records(
        pointer,
        "reconstruction/provision_identities.jsonl",
        [
            {"provision_id": "p1", "document_id": "d1", "display_order": 1},
            {"provision_id": "p2", "document_id": "d1", "display_order": 2},
        ],
    )
    replace_records(
        pointer,
        "domain_boundary/domain_temporal_provision_versions.jsonl",
        [
            {"version_id": "v1", "provision_id": "p2", "verification_status": "VERIFIED"},
        ],
    )
    with pytest.raises(ValueError, match="provision"):
        CorpusBrowser.from_pointer(pointer)


def test_source_urls_never_expose_userinfo(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser
    from labor_law_rag.api.service import _source_url

    pointer = make_pointer(tmp_path)
    private = "https://user:password@vbpl.vn/doc"
    replace_records(
        pointer,
        "logical_units/logical_retrieval_units.jsonl",
        [
            {
                "source_entity_id": "v1",
                "provenance": {"artifact_id": "a1", "official_source_url": private},
            },
        ],
    )
    assert CorpusBrowser.from_pointer(pointer).provision("p1")["versions"][0]["source_url"] is None
    assert _source_url(private) is None


def test_version_without_retrieval_unit_uses_same_artifact_source(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    replace_records(
        pointer,
        "domain_boundary/domain_temporal_provision_versions.jsonl",
        [
            {
                "version_id": "v2",
                "provision_id": "p1",
                "artifact_id": "a1",
                "text_normalized": "Nội dung khác",
                "verification_status": "CANDIDATE",
                "source_content_sha256": "source-hash",
            }
        ],
    )
    versions = CorpusBrowser.from_pointer(pointer).provision("p1")["versions"]
    assert versions[1]["source_url"] == "https://vbpl.vn/doc"
    assert versions[1]["content_verification_status"] is None
    assert versions[1]["verification_status"] == "CANDIDATE"


@pytest.mark.parametrize("target", ["manifest.json", "reconstruction/provision_versions.jsonl"])
def test_rejects_changed_consumed_bytes(tmp_path, target):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    path = tmp_path / "expand" / "offline" / target
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="checksum"):
        CorpusBrowser.from_pointer(pointer)


def test_rejects_other_namespace(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    value = json.loads(pointer.read_text())
    value["namespace"] = "baseline"
    pointer.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="expand"):
        CorpusBrowser.from_pointer(pointer)


def test_added_provision_keeps_explicit_target_without_inventing_parent(tmp_path):
    from labor_law_rag.api.catalog import CorpusBrowser

    pointer = make_pointer(tmp_path)
    corpus = tmp_path / "expand" / "offline"
    name = "domain_boundary/domain_temporal_provision_versions.jsonl"
    data = (
        json.dumps(
            {
                "version_id": "v2",
                "provision_id": "added-p2",
                "version_kind": "ADDING_SOURCE_NEW_PROVISION",
                "target_document_id": "d1",
                "structure_key": ["ARTICLE:1", "CLAUSE:2"],
                "verification_status": "VERIFIED",
                "text_normalized": "Nội dung bổ sung",
            }
        )
        + "\n"
    ).encode()
    (corpus / name).write_bytes(data)
    manifest = json.loads((corpus / "manifest.json").read_text())
    manifest["files"][name]["sha256"] = hashlib.sha256(data).hexdigest()
    manifest_data = json.dumps(manifest).encode()
    (corpus / "manifest.json").write_bytes(manifest_data)
    value = json.loads(pointer.read_text())
    value["corpus_manifest_sha256"] = hashlib.sha256(manifest_data).hexdigest()
    pointer.write_text(json.dumps(value))
    detail = CorpusBrowser.from_pointer(pointer).provision("added-p2")
    assert detail["document"]["document_id"] == "d1"
    assert detail["provision"]["parent_id"] is None
    assert detail["provision"]["identity_status"] == "ADDITION_RECORD"
    assert detail["versions"][0]["text"] == "Nội dung bổ sung"


def test_read_only_web_and_old_endpoints(tmp_path):
    from labor_law_rag.api.server import create_app

    value = browser(tmp_path)
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    with TestClient(create_app(value, frontend, catalog=value)) as client:
        assert client.get("/api/catalog?q=lao+dong").json()["total"] == 1
        assert client.get("/api/catalog?page_size=101").status_code == 422
        assert client.get("/api/documents/d1").status_code == 200
        assert client.get("/api/provisions/p1").json()["total"] == 1
        assert client.get("/api/provisions/missing").status_code == 404
        assert client.get("/api/documents").json()["documents"]
        assert client.get("/api/health").json()["qa_available"] is False
        assert client.post("/api/ask", json={"question": "Test"}).status_code == 503
