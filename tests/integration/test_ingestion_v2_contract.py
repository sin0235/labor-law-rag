import hashlib
import io
import json

import pytest

from labor_law_rag.cross_document import domain_scope
from labor_law_rag.ingestion.acquire import (
    AcquisitionValidationError,
    _already_acquired,
    _load_manifest,
    run_catalog,
    validate_catalog,
)


class Headers(dict):
    def get_content_type(self):
        return self["Content-Type"]


class Response:
    status = 200

    def __init__(self, payload: bytes, url: str):
        self.body = io.BytesIO(payload)
        self.headers = Headers({"Content-Type": "application/json"})
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.body.close()

    def geturl(self):
        return self.url

    def read(self, size):
        return self.body.read(size)


def _artifact(*, stage: str = "SEED") -> dict:
    return {
        "artifact_key": "vbpl-90320-record",
        "source": "vbpl",
        "source_id": "90320",
        "document_key": "45/2019/QH14",
        "catalog_stage": stage,
        "role": "official_record_with_fulltext",
        "selection_reason": "required_seed" if stage == "SEED" else "verified_relation",
        "selection_verification_status": "CANDIDATE" if stage == "SEED" else "VERIFIED",
        "url": "https://example.test/doc/90320",
        "expected_media_types": ["application/json"],
        "required_json_paths": ["success", "statusCode", "data.id", "data.docNum"],
    }


def _catalog(*, stage: str = "SEED") -> dict:
    lineage = {
        "scope_config_sha256": "1" * 64,
        "parent_catalog_sha256": None,
        "verified_relation_queue_sha256": None,
    }
    if stage == "EXPANDED":
        lineage |= {
            "parent_catalog_sha256": "2" * 64,
            "verified_relation_queue_sha256": "3" * 64,
        }
    return {
        "schema_version": 2,
        "catalog_stage": stage,
        "snapshot_cutoff": "2026-09-03",
        "catalog_lineage": lineage,
        "sources": {
            "vbpl": {
                "source_url": "https://example.test/",
                "access": "public_ungated",
                "license": "not_declared",
                "revision": "fixture-v1",
                "limitations": ["Nguồn kiểm thử."],
                "allowed_hosts": ["example.test"],
            }
        },
        "artifacts": [_artifact(stage=stage)],
    }


def test_catalog_v2_accepts_seed_and_expanded_lineage():
    seed = validate_catalog(_catalog(stage="SEED"))
    expanded = validate_catalog(_catalog(stage="EXPANDED"))

    assert seed["catalog_stage"] == "SEED"
    assert seed["artifacts"][0]["selection_verification_status"] == "CANDIDATE"
    assert expanded["catalog_stage"] == "EXPANDED"
    assert expanded["artifacts"][0]["selection_verification_status"] == "VERIFIED"


@pytest.mark.parametrize("catalog_stage", [None, "DRAFT"])
def test_catalog_v2_requires_a_known_stage(catalog_stage):
    catalog = _catalog()
    if catalog_stage is None:
        del catalog["catalog_stage"]
    else:
        catalog["catalog_stage"] = catalog_stage

    with pytest.raises(AcquisitionValidationError, match="catalog_stage"):
        validate_catalog(catalog)


@pytest.mark.parametrize(
    ("artifact_stage", "verification_status"),
    [
        ("SEED", "VERIFIED"),
        ("EXPANDED", "UNKNOWN"),
        ("SEED", "UNKNOWN"),
    ],
)
def test_catalog_v2_rejects_artifact_stage_status_mismatch(artifact_stage, verification_status):
    catalog = _catalog(stage=artifact_stage)
    catalog["artifacts"][0]["selection_verification_status"] = verification_status

    with pytest.raises(
        AcquisitionValidationError,
        match="catalog_stage.*selection_verification_status",
    ):
        validate_catalog(catalog)


def test_expanded_catalog_accepts_unverified_seed_candidate():
    catalog = _catalog(stage="EXPANDED")
    catalog["artifacts"][0]["selection_verification_status"] = "CANDIDATE"
    assert validate_catalog(catalog) is catalog


@pytest.mark.parametrize(
    ("catalog_stage", "artifact_stage", "verification_status"),
    [
        ("SEED", "EXPANDED", "VERIFIED"),
        ("EXPANDED", "SEED", "CANDIDATE"),
    ],
)
def test_catalog_v2_rejects_artifact_from_another_stage(
    catalog_stage, artifact_stage, verification_status
):
    catalog = _catalog(stage=catalog_stage)
    catalog["artifacts"][0]["catalog_stage"] = artifact_stage
    catalog["artifacts"][0]["selection_verification_status"] = verification_status

    with pytest.raises(AcquisitionValidationError, match="catalog_stage"):
        validate_catalog(catalog)


@pytest.mark.parametrize(
    ("stage", "field"),
    [
        ("SEED", "scope_config_sha256"),
        ("EXPANDED", "parent_catalog_sha256"),
        ("EXPANDED", "verified_relation_queue_sha256"),
    ],
)
def test_catalog_v2_requires_stage_lineage(stage, field):
    catalog = _catalog(stage=stage)
    del catalog["catalog_lineage"][field]

    with pytest.raises(AcquisitionValidationError, match=field):
        validate_catalog(catalog)


@pytest.mark.parametrize("field", ["source_id", "document_key"])
def test_catalog_v2_requires_stable_artifact_identity(field):
    catalog = _catalog()
    del catalog["artifacts"][0][field]

    with pytest.raises(AcquisitionValidationError, match=field):
        validate_catalog(catalog)


def test_catalog_v2_rejects_missing_required_companion_artifact():
    catalog = _catalog()
    catalog["artifacts"][0]["required_companion_artifact_key"] = "vbpl-90320-fulltext"

    with pytest.raises(AcquisitionValidationError, match="required companion"):
        validate_catalog(catalog)


def test_acquisition_preserves_raw_bytes_and_writes_manifest_v3(tmp_path, monkeypatch):
    payload = (
        b'{\n  "success": true, "statusCode": 200,\n'
        b'  "data": {"id": "90320", "docNum": " 45/2019/qh14 "}\n}\n'
    )
    catalog = _catalog()
    catalog["artifacts"][0]["source_id"] = "90320"
    catalog["artifacts"][0]["document_key"] = " 45 / 2019 / QH14 "
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(
        "labor_law_rag.ingestion.acquire.urlopen",
        lambda *args, **kwargs: Response(payload, catalog["artifacts"][0]["url"]),
    )

    result = run_catalog(
        catalog_path,
        raw_root=tmp_path / "raw",
        manifest_root=tmp_path / "manifests",
        retries=0,
    )

    payload_sha256 = hashlib.sha256(payload).hexdigest()
    artifact_spec_sha256 = hashlib.sha256(
        json.dumps(
            catalog["artifacts"][0],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    artifact_path = (
        tmp_path
        / "raw"
        / "vbpl"
        / "2026-09-03"
        / f"vbpl__45-2019-qh14__90320__{payload_sha256[:12]}.json"
    )
    manifest = json.loads(
        (tmp_path / "manifests" / "official_sources_2026-09-03.json").read_text(encoding="utf-8")
    )

    assert result["status"] == "SUCCEEDED"
    assert artifact_path.read_bytes() == payload
    assert manifest["schema_version"] == 3
    assert manifest["status"] == "SUCCEEDED"
    assert manifest["catalog_sha256"] == hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    assert manifest["artifacts"][0]["catalog_sha256"] == manifest["catalog_sha256"]
    assert manifest["artifacts"][0]["artifact_spec_sha256"] == artifact_spec_sha256
    assert manifest["artifacts"][0]["sha256"] == payload_sha256
    assert manifest["artifacts"][0]["storage_path"] == artifact_path.as_posix()


def _manifest(status: str) -> dict:
    return {
        "schema_version": 3,
        "snapshot_cutoff": "2026-09-03",
        "timezone": "Asia/Ho_Chi_Minh",
        "status": status,
        "active_catalog_sha256": "4" * 64,
        "catalog_sha256": "4" * 64,
        "processing_runs": [],
        "fetch_runs": [],
        "artifacts": [],
    }


@pytest.mark.parametrize("status", ["SUCCEEDED", "PARTIAL", "INTERRUPTED"])
def test_manifest_v3_accepts_only_terminal_status_values(tmp_path, status):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(_manifest(status)), encoding="utf-8")

    assert _load_manifest(path, "2026-09-03")["status"] == status


@pytest.mark.parametrize("status", ["ACQUIRING", "RUNNING", "FAILED", "DRAFT"])
def test_manifest_v3_rejects_status_outside_contract(tmp_path, status):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(_manifest(status)), encoding="utf-8")

    with pytest.raises(AcquisitionValidationError, match="status"):
        _load_manifest(path, "2026-09-03")


@pytest.mark.parametrize("missing", ["timezone", "active_catalog_sha256"])
def test_manifest_v3_requires_timezone_and_active_catalog_hash(tmp_path, missing):
    manifest = _manifest("SUCCEEDED")
    if missing == "active_catalog_sha256":
        del manifest["active_catalog_sha256"]
        del manifest["catalog_sha256"]
    else:
        del manifest[missing]
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(AcquisitionValidationError):
        _load_manifest(path, "2026-09-03")


@pytest.mark.parametrize(
    "active_hash,catalog_hash",
    [("0" * 63, "0" * 63), ("g" * 64, "g" * 64), ("0" * 64, "1" * 64)],
)
def test_manifest_v3_requires_equal_sha256_hashes(tmp_path, active_hash, catalog_hash):
    manifest = _manifest("SUCCEEDED")
    manifest["active_catalog_sha256"] = active_hash
    manifest["catalog_sha256"] = catalog_hash
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(AcquisitionValidationError, match="active catalog hash"):
        _load_manifest(path, "2026-09-03")


def test_resume_requires_matching_recorded_size_and_validation(tmp_path):
    artifact = _artifact()
    payload = (
        b'{"success": true, "statusCode": 200, "data": {"id": "90320", "docNum": "45/2019/QH14"}}'
    )
    path = tmp_path / "artifact.json"
    path.write_bytes(payload)
    sha256 = hashlib.sha256(payload).hexdigest()
    existing = {
        "artifact_key": artifact["artifact_key"],
        "source": artifact["source"],
        "source_url": artifact["url"],
        "resolved_url": artifact["url"],
        "locator": artifact["url"],
        "retrieved_at": "2026-09-04T12:00:00+00:00",
        "quality_status": "PASSED",
        "validation": {"status": "PASSED"},
        "storage_path": path.as_posix(),
        "source_id": artifact["source_id"],
        "document_key": artifact["document_key"],
        "catalog_stage": artifact["catalog_stage"],
        "selection_verification_status": artifact["selection_verification_status"],
        "artifact_spec_sha256": hashlib.sha256(
            json.dumps(artifact, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "sha256": sha256,
        "byte_size": len(payload),
        "media_type": "application/json",
    }
    policy = {"max_bytes": 1000, "allowed_hosts": ["example.test"]}
    assert _already_acquired(existing, artifact, policy, 1000)
    existing["byte_size"] += 1
    assert not _already_acquired(existing, artifact, policy, 1000)


@pytest.mark.parametrize(
    "payload",
    [
        {"success": False, "statusCode": 200, "data": {"id": "90320", "docNum": "45/2019/QH14"}},
        {"success": True, "statusCode": 500, "data": {"id": "90320", "docNum": "45/2019/QH14"}},
        {"success": True, "statusCode": 200, "data": {"id": "99999", "docNum": "45/2019/QH14"}},
        {"success": True, "statusCode": 200, "data": {"id": "90320", "docNum": "46/2019/QH14"}},
    ],
    ids=["success-false", "status-not-success", "source-id-mismatch", "document-key-mismatch"],
)
def test_vbpl_response_validation_is_fail_closed(tmp_path, monkeypatch, payload):
    catalog = _catalog()
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    response_bytes = json.dumps(payload).encode()
    monkeypatch.setattr(
        "labor_law_rag.ingestion.acquire.urlopen",
        lambda *args, **kwargs: Response(response_bytes, catalog["artifacts"][0]["url"]),
    )

    run_catalog(
        catalog_path,
        raw_root=tmp_path / "raw",
        manifest_root=tmp_path / "manifests",
        retries=0,
    )

    manifest = json.loads((tmp_path / "manifests" / "official_sources_2026-09-03.json").read_text())
    assert manifest["status"] == "PARTIAL"
    assert manifest["artifacts"] == []
    assert manifest["fetch_runs"][-1]["status"] == "FAILED"


def test_domain_scope_exposes_only_current_domain_enum_values():
    assert domain_scope.DOMAIN_SCOPE_VALUES == frozenset(
        {
            "HDLD_LIFECYCLE",
            "BHTN_TERMINATION",
            "BHXH_HDLD",
            "BOUNDARY",
            "OUT_OF_SCOPE",
            "UNKNOWN",
        }
    )
