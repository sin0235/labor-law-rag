import hashlib
import json

import pytest

from labor_law_rag.cross_document.source_coverage import (
    _TOPICS,
    SourceCoverageError,
    _is_fallback_eligible,
    _verify_manifest,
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
