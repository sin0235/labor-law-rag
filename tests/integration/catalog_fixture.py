"""Tiện ích tạo catalog v2 tối thiểu cho các fixture integration."""

from __future__ import annotations

from copy import deepcopy


def catalog_v2(catalog: dict, *, stage: str = "SEED") -> dict:
    """Bổ sung contract v2 mà không thay đổi dữ liệu nghiệp vụ của fixture."""

    value = deepcopy(catalog)
    value["schema_version"] = 2
    value["catalog_stage"] = stage
    value["catalog_lineage"] = {
        "scope_config_sha256": "a" * 64,
        "parent_catalog_sha256": None,
        "verified_relation_queue_sha256": None,
    }
    expected_status = "CANDIDATE" if stage == "SEED" else "VERIFIED"
    for index, artifact in enumerate(value["artifacts"]):
        artifact.setdefault("source_id", f"fixture-{index}")
        artifact.setdefault("document_key", f"FIXTURE/{index}")
        artifact["catalog_stage"] = stage
        artifact.setdefault("selection_verification_status", expected_status)
        artifact.setdefault("selection_reason", "fixture")
        artifact.setdefault("domain_clusters", ["HDLD_LIFECYCLE"])
    return value
