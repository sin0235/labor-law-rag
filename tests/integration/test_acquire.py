import hashlib
import io
import json
import threading
import time
from datetime import UTC, datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

from labor_law_rag.ingestion.acquire import (
    AcquisitionValidationError,
    _load_manifest,
    _normalize_document_key,
    _open_checked,
    _write_manifest,
    acquire,
    run_catalog,
    validate_catalog,
)


class Headers(dict):
    def get_content_type(self):
        return self["Content-Type"]


class Response:
    status = 200

    def __init__(self, payload, media_type, url):
        self.body = io.BytesIO(payload)
        self.headers = Headers({"Content-Type": media_type})
        self.url = url

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.body.close()

    def geturl(self):
        return self.url

    def read(self, size):
        return self.body.read(size)


def source_policy(host):
    return {
        "source_url": f"https://{host}/",
        "access": "public_ungated",
        "license": "not_declared",
        "revision": None,
        "limitations": ["Test source."],
        "allowed_hosts": [host],
    }


def test_acquire_quarantines_partial_download_and_preserves_existing_artifact(
    tmp_path, monkeypatch
):
    payload = b"official legal artifact"
    url = "https://example.test/artifact.pdf"
    monkeypatch.setattr(
        "labor_law_rag.ingestion.acquire.urlopen",
        lambda *args, **kwargs: Response(payload, "application/pdf", url),
    )
    cutoff = datetime.now(UTC).date().isoformat()
    raw_root = tmp_path / "raw"
    manifest_root = tmp_path / "manifests"

    with pytest.raises(AcquisitionValidationError, match="max_bytes"):
        acquire(
            "congbao",
            url,
            cutoff,
            raw_root=raw_root,
            manifest_root=manifest_root,
            max_bytes=len(payload) - 1,
            source_id="artifact",
            document_key="01/2026/QH14",
        )
    artifact = acquire(
        "congbao",
        url,
        cutoff,
        raw_root=raw_root,
        manifest_root=manifest_root,
        source_id="artifact",
        document_key="01/2026/QH14",
    )

    artifact_path = (
        raw_root
        / "congbao"
        / cutoff
        / (f"congbao__01-2026-qh14__artifact__{hashlib.sha256(payload).hexdigest()[:12]}.pdf")
    )
    modified_at = artifact_path.stat().st_mtime_ns
    duplicate = acquire(
        "congbao",
        url,
        cutoff,
        raw_root=raw_root,
        manifest_root=manifest_root,
        source_id="artifact",
        document_key="01/2026/QH14",
    )

    assert artifact_path.read_bytes() == payload
    assert artifact_path.stat().st_mtime_ns == modified_at
    assert artifact["storage_path"] == artifact_path.as_posix()
    assert duplicate["storage_path"] == artifact_path.as_posix()

    manifest = json.loads(
        (manifest_root / f"official_sources_{cutoff}.json").read_text(encoding="utf-8")
    )
    assert [run["status"] for run in manifest["fetch_runs"]] == [
        "FAILED",
        "SUCCEEDED",
        "SUCCEEDED",
    ]
    assert manifest["artifacts"] == [duplicate]
    assert len(list((raw_root / "quarantine" / "congbao" / cutoff).glob("*.part"))) == 1


def test_catalog_retries_validates_json_and_resumes_completed_artifact(tmp_path, monkeypatch):
    cutoff = datetime.now(UTC).date().isoformat()
    url = "https://example.test/document.json"
    payload = json.dumps(
        {"success": True, "statusCode": 200, "data": {"id": "175027", "docNum": "01/2026/QH14"}}
    ).encode()
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": cutoff,
        "catalog_lineage": {
            "scope_config_sha256": "a" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {"vbpl": source_policy("example.test")},
        "artifacts": [
            {
                "artifact_key": "vbpl-175027-metadata",
                "source": "vbpl",
                "source_id": "175027",
                "document_key": "01/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": url,
                "expected_media_types": ["application/json"],
                "required_json_paths": ["success", "data.id"],
            }
        ],
    }
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    raw_root = tmp_path / "raw"
    manifest_root = tmp_path / "manifests"

    dry_run = run_catalog(catalog_path, dry_run=True)
    assert dry_run["status"] == "VALID"
    assert not manifest_root.exists()

    calls = 0

    def flaky_urlopen(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise URLError("temporary failure")
        return Response(payload, "application/json", url)

    monkeypatch.setattr("labor_law_rag.ingestion.acquire.urlopen", flaky_urlopen)
    result = run_catalog(
        catalog_path,
        raw_root=raw_root,
        manifest_root=manifest_root,
        retries=1,
        retry_backoff=0,
    )
    assert result["status"] == "SUCCEEDED"
    assert result["succeeded"] == 1
    assert calls == 2

    def unexpected_urlopen(*args, **kwargs):
        raise AssertionError("completed artifact must be resumed without a network request")

    monkeypatch.setattr("labor_law_rag.ingestion.acquire.urlopen", unexpected_urlopen)
    resumed = run_catalog(catalog_path, raw_root=raw_root, manifest_root=manifest_root)
    assert resumed["status"] == "SUCCEEDED"
    assert resumed["skipped"] == 1

    manifest = json.loads(
        (manifest_root / f"official_sources_{cutoff}.json").read_text(encoding="utf-8")
    )
    assert [attempt["status"] for attempt in manifest["fetch_runs"][0]["attempts"]] == [
        "FAILED",
        "SUCCEEDED",
    ]
    assert manifest["artifacts"][0]["quality_status"] == "PASSED"


def test_catalog_reconciles_stale_and_duplicate_manifest_artifacts(tmp_path, monkeypatch):
    cutoff = datetime.now(UTC).date().isoformat()
    url = "https://example.test/current.json"
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": cutoff,
        "catalog_lineage": {
            "scope_config_sha256": "a" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {"vbpl": source_policy("example.test")},
        "artifacts": [
            {
                "artifact_key": "current-artifact",
                "source": "vbpl",
                "source_id": "90320",
                "document_key": "45/2019/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": url,
                "expected_media_types": ["application/json"],
                "required_json_paths": ["success", "data.id"],
            }
        ],
    }
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    manifest_root = tmp_path / "manifests"
    manifest_root.mkdir()
    catalog_hash = hashlib.sha256(catalog_path.read_bytes()).hexdigest()
    (manifest_root / f"official_sources_{cutoff}.json").write_text(
        json.dumps(
            {
                "schema_version": 3,
                "snapshot_cutoff": cutoff,
                "timezone": "Asia/Ho_Chi_Minh",
                "active_catalog_sha256": catalog_hash,
                "catalog_sha256": catalog_hash,
                "status": "SUCCEEDED",
                "processing_runs": [],
                "fetch_runs": [],
                "artifacts": [
                    {
                        "artifact_id": "older",
                        "artifact_key": "current-artifact",
                        "source_url": url,
                    },
                    {
                        "artifact_id": "stale",
                        "artifact_key": "stale-artifact",
                        "source_url": "https://example.test/stale.json",
                    },
                    {
                        "artifact_id": "latest",
                        "artifact_key": "current-artifact",
                        "source_url": url,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "labor_law_rag.ingestion.acquire._already_acquired",
        lambda *args: True,
    )

    result = run_catalog(
        catalog_path,
        raw_root=tmp_path / "raw",
        manifest_root=manifest_root,
    )

    manifest = json.loads(
        (manifest_root / f"official_sources_{cutoff}.json").read_text(encoding="utf-8")
    )
    assert result["status"] == "SUCCEEDED"
    assert result["skipped"] == 1
    assert [item["artifact_id"] for item in manifest["artifacts"]] == ["latest"]
    assert manifest["fetch_runs"] == []


def test_targeted_catalog_run_keeps_manifest_partial_until_full_catalog_is_acquired(
    tmp_path, monkeypatch
):
    cutoff = datetime.now(UTC).date().isoformat()
    first_url = "https://example.test/first.json"
    second_url = "https://example.test/second.json"
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": cutoff,
        "catalog_lineage": {
            "scope_config_sha256": "a" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {"vbpl": source_policy("example.test")},
        "artifacts": [
            {
                "artifact_key": key,
                "source": "vbpl",
                "source_id": source_id,
                "document_key": "45/2019/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": url,
                "expected_media_types": ["application/json"],
                "required_json_paths": ["success", "data.id"],
            }
            for key, source_id, url in (
                ("first-artifact", "1", first_url),
                ("second-artifact", "2", second_url),
            )
        ],
    }
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    monkeypatch.setattr(
        "labor_law_rag.ingestion.acquire._already_acquired",
        lambda *args: True,
    )
    result = run_catalog(
        catalog_path,
        raw_root=tmp_path / "raw",
        manifest_root=tmp_path / "manifests",
        artifact_keys={"first-artifact"},
    )
    manifest = json.loads(
        (tmp_path / "manifests" / f"official_sources_{cutoff}.json").read_text(encoding="utf-8")
    )
    assert result["status"] == "SUCCEEDED"
    assert manifest["status"] == "PARTIAL"


def test_load_manifest_applies_requested_catalog_hash(tmp_path):
    cutoff = datetime.now(UTC).date().isoformat()
    manifest_path = tmp_path / "manifest.json"
    old_hash = "a" * 64
    new_hash = "b" * 64
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "snapshot_cutoff": cutoff,
                "timezone": "Asia/Ho_Chi_Minh",
                "active_catalog_sha256": old_hash,
                "catalog_sha256": old_hash,
                "status": "SUCCEEDED",
                "processing_runs": [],
                "fetch_runs": [],
                "artifacts": [],
            }
        ),
        encoding="utf-8",
    )

    loaded = _load_manifest(manifest_path, cutoff, catalog_sha256=new_hash)

    assert loaded["active_catalog_sha256"] == new_hash
    assert loaded["catalog_sha256"] == new_hash


def test_open_checked_rejects_unapproved_redirect_before_following(tmp_path, monkeypatch):
    calls = []
    request = Request("https://example.test/document.pdf")

    def redirecting_urlopen(current, **kwargs):
        calls.append(current.full_url)
        raise HTTPError(
            current.full_url,
            302,
            "redirect",
            {"Location": "https://evil.test/document.pdf"},
            io.BytesIO(),
        )

    monkeypatch.setattr("labor_law_rag.ingestion.acquire.urlopen", redirecting_urlopen)

    with pytest.raises(AcquisitionValidationError, match="host is not allowed"):
        _open_checked(request, timeout=1, allowed_hosts=["example.test"])

    assert calls == ["https://example.test/document.pdf"]


def test_catalog_parallel_workers_download_concurrently_and_write_manifest_on_main_thread(
    tmp_path, monkeypatch
):
    cutoff = datetime.now(UTC).date().isoformat()
    payload = json.dumps(
        {"success": True, "statusCode": 200, "data": {"id": "parallel", "docNum": "01/2026/QH14"}}
    ).encode()
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": cutoff,
        "catalog_lineage": {
            "scope_config_sha256": "a" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {"vbpl": source_policy("example.test")},
        "artifacts": [
            {
                "artifact_key": f"parallel-{index}",
                "source": "vbpl",
                "source_id": "parallel",
                "document_key": "01/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": f"https://example.test/{index}.json",
                "expected_media_types": ["application/json"],
                "required_json_paths": ["success", "data.id"],
            }
            for index in range(4)
        ],
    }
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    lock = threading.Lock()
    active = 0
    max_active = 0

    def delayed_urlopen(request, **kwargs):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.02)
        with lock:
            active -= 1
        return Response(payload, "application/json", request.full_url)

    write_threads = []
    main_thread = threading.get_ident()

    def recording_write(path, manifest):
        write_threads.append(threading.get_ident())
        _write_manifest(path, manifest)

    monkeypatch.setattr("labor_law_rag.ingestion.acquire.urlopen", delayed_urlopen)
    monkeypatch.setattr("labor_law_rag.ingestion.acquire._write_manifest", recording_write)

    result = run_catalog(
        catalog_path,
        raw_root=tmp_path / "raw",
        manifest_root=tmp_path / "manifests",
        workers=2,
    )

    manifest = json.loads(
        (tmp_path / "manifests" / f"official_sources_{cutoff}.json").read_text(encoding="utf-8")
    )
    assert result["status"] == "SUCCEEDED"
    assert max_active == 2
    assert set(write_threads) == {main_thread}
    assert len(manifest["artifacts"]) == 4
    assert len(manifest["fetch_runs"]) == 4


def test_catalog_checkpoints_large_run_and_flushes_on_interrupt(tmp_path, monkeypatch):
    cutoff = datetime.now(UTC).date().isoformat()
    payload = json.dumps(
        {"success": True, "statusCode": 200, "data": {"id": "test", "docNum": "01/2026/QH14"}}
    ).encode()
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": cutoff,
        "catalog_lineage": {
            "scope_config_sha256": "a" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {"vbpl": source_policy("example.test")},
        "artifacts": [
            {
                "artifact_key": f"artifact-{index}",
                "source": "vbpl",
                "source_id": "test",
                "document_key": "01/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": f"https://example.test/{index}.json",
                "expected_media_types": ["application/json"],
                "required_json_paths": ["success", "data.id"],
            }
            for index in range(102)
        ],
    }
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")
    manifest_root = tmp_path / "manifests"
    calls = 0

    class InterruptingResponse(Response):
        def __init__(self, payload, media_type, url):
            super().__init__(payload, media_type, url)
            self.read_once = False

        def read(self, size):
            if self.read_once:
                raise KeyboardInterrupt
            self.read_once = True
            return super().read(size)

    def interrupting_urlopen(request, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 102:
            return InterruptingResponse(payload, "application/json", request.full_url)
        return Response(payload, "application/json", request.full_url)

    writes = 0

    def counting_write(path, manifest):
        nonlocal writes
        writes += 1
        _write_manifest(path, manifest)

    monkeypatch.setattr("labor_law_rag.ingestion.acquire.urlopen", interrupting_urlopen)
    monkeypatch.setattr("labor_law_rag.ingestion.acquire._write_manifest", counting_write)

    with pytest.raises(KeyboardInterrupt):
        run_catalog(
            catalog_path,
            raw_root=tmp_path / "raw",
            manifest_root=manifest_root,
        )

    manifest = json.loads(
        (manifest_root / f"official_sources_{cutoff}.json").read_text(encoding="utf-8")
    )
    assert writes == 3
    assert len(manifest["artifacts"]) == 101
    assert len(manifest["fetch_runs"]) == 102
    assert manifest["fetch_runs"][-1]["error_type"] == "KeyboardInterrupt"
    assert manifest["processing_runs"][-1]["succeeded"] == 101
    assert manifest["processing_runs"][-1]["status"] == "INTERRUPTED"
    assert manifest["processing_runs"][-1]["ended_at"]
    assert len(list((tmp_path / "raw" / "quarantine" / "vbpl" / cutoff).glob("*.part"))) == 1


def test_catalog_rejects_urls_outside_source_policy():
    catalog = {
        "schema_version": 2,
        "catalog_stage": "SEED",
        "snapshot_cutoff": datetime.now(UTC).date().isoformat(),
        "catalog_lineage": {
            "scope_config_sha256": "a" * 64,
            "parent_catalog_sha256": None,
            "verified_relation_queue_sha256": None,
        },
        "sources": {"vbpl": source_policy("vbpl.vn")},
        "artifacts": [
            {
                "artifact_key": "wrong-host",
                "source": "vbpl",
                "source_id": "wrong",
                "document_key": "01/2026/QH14",
                "catalog_stage": "SEED",
                "selection_verification_status": "CANDIDATE",
                "selection_reason": "fixture",
                "url": "https://example.test/document.json",
            }
        ],
    }
    with pytest.raises(AcquisitionValidationError, match="host is not allowed"):
        validate_catalog(catalog)


def test_redirect_policy_and_magic_validation_are_enforced(tmp_path, monkeypatch):
    cutoff = datetime.now(UTC).date().isoformat()
    url = "https://example.test/document.pdf"
    manifest_root = tmp_path / "manifests"

    monkeypatch.setattr(
        "labor_law_rag.ingestion.acquire.urlopen",
        lambda *args, **kwargs: Response(b"%PDF-valid", "application/pdf", "https://evil.test/x"),
    )
    with pytest.raises(AcquisitionValidationError, match="host is not allowed"):
        acquire(
            "congbao",
            url,
            cutoff,
            raw_root=tmp_path / "redirect-raw",
            manifest_root=manifest_root,
            allowed_hosts=["example.test"],
            source_id="123",
            document_key="01/2026/QH14",
        )

    monkeypatch.setattr(
        "labor_law_rag.ingestion.acquire.urlopen",
        lambda *args, **kwargs: Response(b"<html>error</html>", "application/pdf", url),
    )
    raw_root = tmp_path / "magic-raw"
    with pytest.raises(AcquisitionValidationError, match="magic bytes"):
        acquire(
            "congbao",
            url,
            cutoff,
            raw_root=raw_root,
            manifest_root=manifest_root,
            allowed_hosts=["example.test"],
            expected_media_types=["application/pdf"],
            expected_magic_hex="255044462d",
            source_id="123",
            document_key="01/2026/QH14",
        )
    assert len(list((raw_root / "quarantine" / "congbao" / cutoff).glob("*.part"))) == 1


def test_normalize_document_key_strips_legal_prefixes():
    """Kiểm tra việc chuẩn hóa khóa văn bản loại bỏ tiền tố loại văn bản."""
    assert (
        _normalize_document_key("Nghị quyết số: 528/2018/UBTVQH14")
        == _normalize_document_key("528/2018/UBTVQH14")
        == "528/2018/UBTVQH14"
    )
    assert (
        _normalize_document_key("Nghị định số 145/2020/NĐ-CP")
        == _normalize_document_key("145/2020/NĐ-CP")
        == "145/2020/NĐ-CP"
    )
    assert _normalize_document_key("Thông tư số: 06/2021/TT-BLĐTBXH") == "06/2021/TT-BLĐTBXH"
    assert _normalize_document_key("Không số") == "KHÔNGSỐ"
    assert (
        _normalize_document_key("Bộ Pháp điển điện tử 2026-06-30") == "BỘPHÁPĐIỂNĐIỆNTỬ2026-06-30"
    )


def test_manifest_writer_preserves_previous_bytes(tmp_path):
    path = tmp_path / "official_sources_2026-09-04.json"
    first = {"schema_version": 3, "status": "PARTIAL"}
    second = {"schema_version": 3, "status": "SUCCEEDED"}

    _write_manifest(path, first)
    first_bytes = path.read_bytes()
    _write_manifest(path, second)

    backups = list((tmp_path / ".history").glob("official_sources_2026-09-04.json.*.bak"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == first_bytes
    assert json.loads(path.read_text(encoding="utf-8")) == second
