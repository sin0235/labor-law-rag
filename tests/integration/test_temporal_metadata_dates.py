"""Ngày metadata phải khớp raw, identity và assertion trước khi vào temporal."""

import hashlib
import json

import pytest

from labor_law_rag.temporal.reconstruct import (
    ReconstructionError,
    _effectivity_bounds,
    _metadata_effectivity,
    _official_metadata_date_evidence,
)


def _fixture(tmp_path):
    path = tmp_path / "official.json"
    path.write_text(json.dumps({"data": {"id": 17, "effFrom": "2025-08-03T00:00:00"}}))
    document = {
        "artifact_id": "raw",
        "external_id": "17",
        "effective_from": "2025-08-03",
        "effectivity_status_raw": "Còn hiệu lực",
    }
    record = {
        "source": "vbpl",
        "storage_path": str(path),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    metadata = _metadata_effectivity(document, None, "2026-09-04")
    assert metadata is not None
    return document, record, metadata


def test_official_date_has_source_attribute_evidence_without_fake_provision(tmp_path):
    document, record, metadata = _fixture(tmp_path)
    evidence = _official_metadata_date_evidence(document, metadata, {"raw": record}, {})
    assert evidence is not None
    assert evidence["normalized_value"] == "2025-08-03"
    assert evidence["artifact_locator"] == "$.data.effFrom"
    assert evidence["source_value"] == "2025-08-03T00:00:00"
    start, state, provision, _ = _effectivity_bounds(
        {
            "reconciliation_status": "VERIFIED_OFFICIAL_METADATA_DATE",
            "verified_dates": [evidence["normalized_value"]],
            "evidence": [evidence],
        }
    )
    assert (start, state, provision) == ("2025-08-03", "KNOWN", None)


@pytest.mark.parametrize("change", ["checksum", "identity", "date"])
def test_metadata_date_rejects_mismatched_raw_even_if_other_fields_match(tmp_path, change):
    document, record, metadata = _fixture(tmp_path)
    if change == "checksum":
        record["sha256"] = "stale"
    elif change == "identity":
        document["external_id"] = "18"
    else:
        metadata["valid_from"] = "2025-08-04"
    with pytest.raises(ReconstructionError, match=change):
        _official_metadata_date_evidence(document, metadata, {"raw": record}, {})


def test_metadata_cannot_override_conflicting_body_date(tmp_path):
    document, _, _ = _fixture(tmp_path)
    assert (
        _metadata_effectivity(
            document,
            {"reconciliation_status": "CONFLICT", "verified_dates": ["2025-08-04"]},
            "2026-09-04",
        )
        is None
    )
