"""Gộp điểm cửa sổ B0 trước khi hợp nhất thứ hạng."""

from __future__ import annotations

from collections.abc import Iterable
from math import isfinite
from pathlib import Path

_B0_SNAPSHOT = "2026-09-04"


def collapse_b0_window_hits(hits: Iterable[dict]) -> list[dict]:
    """Gộp một kênh điểm cửa sổ về Điều-version bằng điểm cao nhất trước RRF."""
    best_by_version: dict[str, dict] = {}
    for hit in hits:
        if not isinstance(hit, dict):
            raise TypeError("B0 hit must be an object")
        unit_id = hit.get("unit_id")
        version_id = hit.get("source_entity_id")
        raw_score = hit.get("score")
        if not isinstance(unit_id, str) or not unit_id:
            raise ValueError("B0 hit is missing unit_id")
        if not isinstance(version_id, str) or not version_id:
            raise ValueError("B0 hit is missing source_entity_id")
        if raw_score is None or isinstance(raw_score, (bool, str, bytes)):
            raise TypeError("B0 score must be numeric")
        try:
            score = float(raw_score)
        except TypeError as error:
            raise TypeError("B0 score must be numeric") from error
        except (ValueError, OverflowError) as error:
            raise ValueError("B0 score must be a finite number") from error
        if not isfinite(score):
            raise ValueError("B0 score must be a finite number")

        current = best_by_version.get(version_id)
        if (
            current is None
            or score > current["score"]
            or (score == current["score"] and unit_id < current["best_window_unit_id"])
        ):
            best_by_version[version_id] = {
                "source_entity_id": version_id,
                "score": score,
                "best_window_unit_id": unit_id,
            }
    return sorted(
        best_by_version.values(),
        key=lambda row: (-row["score"], row["source_entity_id"]),
    )


def b0_eligible_versions(
    versions: Iterable[dict], eligible_source_version_ids: set[str]
) -> set[str]:
    """Điều-version B0 đủ điều kiện nếu có ít nhất một provision-version nguồn đủ điều kiện."""
    return {
        row["version_id"]
        for row in versions
        if eligible_source_version_ids & set(row["source_version_ids"])
    }


def resolve_b0_units_path(metadata_dir: str | Path, metadata_manifest: dict) -> Path:
    """Đọc đúng corpus B0 theo path và checksum đã bind trong manifest."""
    from labor_law_rag.indexing.metadata import MetadataIndexError, _load_verified_run, _sha256

    inputs = metadata_manifest.get("inputs")
    units_input = inputs.get("logical_retrieval_units.jsonl") if isinstance(inputs, dict) else None
    run_input = inputs.get("run.json") if isinstance(inputs, dict) else None
    if (
        not isinstance(units_input, dict)
        or not isinstance(units_input.get("path"), str)
        or not isinstance(units_input.get("sha256"), str)
        or not isinstance(run_input, dict)
        or not isinstance(run_input.get("path"), str)
        or not isinstance(run_input.get("sha256"), str)
    ):
        raise MetadataIndexError("metadata B0 thiếu lineage logical units/run.json")

    declared = Path(units_input["path"])
    snapshot = metadata_manifest.get("snapshot_cutoff")
    if snapshot != _B0_SNAPSHOT:
        raise MetadataIndexError(f"B0 chỉ hỗ trợ snapshot {_B0_SNAPSHOT}")
    units_path = declared
    if not units_path.is_file() or _sha256(units_path) != units_input["sha256"]:
        raise MetadataIndexError("corpus B0 không khớp hash trong metadata manifest")
    run_path = units_path.parent / "run.json"
    if not run_path.is_file() or _sha256(run_path) != run_input["sha256"]:
        raise MetadataIndexError("run.json B0 không khớp metadata manifest")
    run, actual_snapshot, actual_units_sha256 = _load_verified_run(units_path)
    if (
        actual_snapshot != snapshot
        or actual_units_sha256 != units_input["sha256"]
        or run.get("logical_units_run_id") != metadata_manifest.get("source_run_id")
        or Path(run_input["path"]).resolve() != Path(declared.parent / "run.json").resolve()
    ):
        raise MetadataIndexError("lineage corpus B0 chuẩn không khớp metadata manifest")
    return units_path
