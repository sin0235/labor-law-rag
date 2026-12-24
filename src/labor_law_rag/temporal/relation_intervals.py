"""Gắn chiều thời gian cho quan hệ đã xác minh nguồn mà không suy diễn khoảng hiệu lực."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _verified_artifacts
from labor_law_rag.temporal.interval_coverage import unresolved_transition_ids
from labor_law_rag.temporal.promotion import (
    _atomic_outputs,
    _load_selected,
    _require_inputs,
    _run,
    _verified_output,
)
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)

_OUTPUTS = (
    "relation_interval_decisions.jsonl",
    "normative_domain_relations.jsonl",
    "relation_temporal_review_queue.jsonl",
)
_SOURCE_INTERVAL_TYPES = {"REFERENCES", "DETAILS_OR_GUIDES"}
_CAUSAL_TYPES = {"AMENDS", "REPEALS", "REPLACES", "CORRECTS"}
_PROVENANCE_TYPES = {"LEGAL_BASIS", "CONSOLIDATES"}
_REVIEWABLE_DECISIONS = {
    "NEEDS_VERIFIED_ACTION_BINDING",
    "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED",
    "SOURCE_VERSION_END_UNKNOWN",
    "SOURCE_VERSION_START_UNKNOWN",
    "SOURCE_VERSION_INTERVAL_CONFLICT",
    "NO_SOURCE_VERSION_BINDING",
}
_UNRESOLVED_REVIEW_DECISION = "REVIEWED_NO_DIRECT_INTERVAL_FOUND"
_POSITIVE_REVIEW_DECISION = "VERIFIED_DIRECT_OFFICIAL_SOURCE_INTERVAL"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _official_cessation_interval(
    review: dict,
    relation: dict,
    version: dict,
    manifest: dict,
    source_interval: dict | None = None,
) -> None:
    """Biên của source version lấy từ lệnh toàn văn bản, không suy từ trạng thái Còn hiệu lực."""
    from labor_law_rag.cross_document.action_targets import _normalized_number
    from labor_law_rag.temporal.domain_boundary import _verified_document_cessation_span

    start_record = manifest.get(review.get("interval_artifact_key"))
    end_record = manifest.get(review.get("ending_artifact_key"))
    if (
        start_record is None
        or end_record is None
        or any(
            _sha256(Path(row["storage_path"])) != row["sha256"]
            for row in (start_record, end_record)
        )
    ):
        raise ValueError("cessation interval thiếu raw đã xác minh")
    start = json.loads(Path(start_record["storage_path"]).read_text(encoding="utf-8"))["data"]
    end = json.loads(Path(end_record["storage_path"]).read_text(encoding="utf-8"))["data"]
    verified_start = str(start.get("effFrom", "")).split("T", 1)[0]
    if source_interval is not None:
        if source_interval.get("start_bound_state") != "KNOWN":
            raise ValueError("cessation interval thiếu biên bắt đầu đã xác minh")
        verified_start = source_interval.get("valid_from")
    if (
        start_record["artifact_id"] != relation.get("artifact_id")
        or version.get("artifact_id") != start_record["artifact_id"]
        or str(start.get("id")) != str(review.get("source_external_id"))
        or str(end.get("id")) != str(review.get("ending_external_id"))
        or _normalized_number(start.get("docNum", ""))
        != _normalized_number(review.get("source_document_number", ""))
        or verified_start != review.get("valid_from")
        or str(end.get("effFrom", "")).split("T", 1)[0] != review.get("valid_to")
        or not review.get("valid_from", "") < review.get("valid_to", "")
    ):
        raise ValueError("cessation interval sai identity hoặc ngày")
    _verified_document_cessation_span(
        end,
        start["docNum"],
        review.get("ending_artifact_locator", ""),
        review.get("ending_span_sha256", ""),
        review.get("ending_parent_locator"),
        review.get("ending_parent_sha256"),
    )


def _unique_index(rows: list[dict], key: str, label: str) -> dict[str, dict]:
    indexed = {}
    for row in rows:
        value = row.get(key)
        if not isinstance(value, str) or value in indexed:
            raise ValueError(f"{label} có {key} thiếu hoặc trùng: {value}")
        indexed[value] = row
    return indexed


def _verified_run(directory: Path, label: str, catalog_sha256: str, snapshot: str) -> dict:
    run = _run(directory / "run.json", label)
    if run.get("catalog_sha256") != catalog_sha256 or run.get("snapshot_cutoff") != snapshot:
        raise ValueError(f"{label} không khớp catalog hoặc snapshot")
    return run


def _validate_dependencies(
    relation_run: dict,
    reconstruction_run: dict,
    promotion_run: dict,
    scope_run: dict,
    boundary_run: dict,
    checksums: dict[str, str],
) -> None:
    _require_inputs(
        relation_run,
        {
            "reconstruction_provision_versions.jsonl": checksums["reconstruction_versions"],
        },
        "relation interval source versions",
    )
    expected = (
        (promotion_run, "reconstruction_effectivity_intervals.jsonl", "reconstruction_intervals"),
        (scope_run, "promotion_normative_effectivity_intervals.jsonl", "promotion_intervals"),
        (boundary_run, "promotion_normative_effectivity_intervals.jsonl", "promotion_intervals"),
        (boundary_run, "domain_scope_normative_intervals.jsonl", "domain_scope_intervals"),
        (
            boundary_run,
            "domain_source_verified_relations.jsonl",
            "source_verified_relations",
        ),
    )
    for run, input_name, checksum_name in expected:
        if run.get("inputs", {}).get(input_name) != checksums[checksum_name]:
            raise ValueError(f"dependency checksum không khớp: {input_name}")
    if (
        relation_run.get("output_sha256", {}).get("source_verified_domain_relations.jsonl")
        != checksums["source_verified_relations"]
    ):
        raise ValueError("domain relation run không khớp relation input")


def _group_intervals(rows: list[dict], label: str) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    interval_ids = set()
    for row in rows:
        version_id = row.get("version_id")
        interval_id = row.get("interval_id")
        if (
            not isinstance(version_id, str)
            or not isinstance(interval_id, str)
            or interval_id in interval_ids
        ):
            raise ValueError(f"{label} có interval thiếu hoặc trùng: {interval_id}")
        interval_ids.add(interval_id)
        grouped.setdefault(version_id, []).append(row)
    for intervals in grouped.values():
        intervals.sort(key=lambda row: (row.get("valid_from") or "", row["interval_id"]))
    return grouped


def _interval_bounds(interval: dict) -> tuple:
    return (
        interval.get("valid_from"),
        interval.get("valid_to"),
        interval.get("start_bound_state"),
        interval.get("end_bound_state"),
    )


def _merge_intervals(
    reconstruction: list[dict],
    promotion: list[dict],
    domain_temporal: list[dict],
) -> dict[str, tuple[list[dict], str]]:
    merged = {
        version_id: (intervals, "RECONSTRUCTION")
        for version_id, intervals in _group_intervals(
            reconstruction, "reconstruction intervals"
        ).items()
    }
    promotion_by_version = _group_intervals(promotion, "promotion intervals")
    for version_id, intervals in promotion_by_version.items():
        merged[version_id] = (intervals, "TRANSITION_PROMOTION")

    for version_id, intervals in _group_intervals(
        domain_temporal, "domain temporal intervals"
    ).items():
        previous = merged.get(version_id)
        if previous is not None and len(previous[0]) == len(intervals) == 1:
            old, new = previous[0][0], intervals[0]
            if old.get("start_bound_state") == "KNOWN" and (
                new.get("start_bound_state") != "KNOWN"
                or old.get("valid_from") != new.get("valid_from")
            ):
                raise ValueError(f"domain temporal làm hạ cấp start bound: {version_id}")
            if old.get("end_bound_state") == "KNOWN" and (
                new.get("end_bound_state") != "KNOWN" or old.get("valid_to") != new.get("valid_to")
            ):
                raise ValueError(f"domain temporal làm hạ cấp end bound: {version_id}")
        merged[version_id] = (intervals, "DOMAIN_TEMPORAL")
    return merged


def _manifest_records(path: Path, catalog: dict, catalog_sha256: str) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("artifacts"), list):
        raise TypeError("source manifest không hợp lệ")
    if data.get("snapshot_cutoff") != catalog.get("snapshot_cutoff"):
        raise ValueError("source manifest không khớp snapshot")
    return {
        artifact["artifact_key"]: record
        for artifact, record in _verified_artifacts(catalog, data, catalog_sha256)
    }


def _json_value(payload: dict, locator: str) -> object:
    if not locator.startswith("$."):
        raise ValueError(f"JSON locator không hợp lệ: {locator}")
    value: object = payload
    for key in locator[2:].split("."):
        if not isinstance(value, dict) or key not in value:
            raise ValueError(f"JSON locator không tồn tại: {locator}")
        value = value[key]
    return value


def _load_reviews(
    path: Path,
    manifest_path: Path,
    catalog: dict,
    catalog_sha256: str,
    versions: dict[str, dict],
    relations: dict[str, dict],
    source_intervals: dict | None = None,
) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict)
        or data.get("schema_version") not in {1, 2}
        or data.get("catalog_sha256") != catalog_sha256
        or data.get("snapshot_cutoff") != catalog.get("snapshot_cutoff")
        or data.get("normative_graph_eligible") is not False
        or not isinstance(data.get("reviews"), list)
    ):
        raise ValueError("relation temporal review không khớp snapshot")
    manifest = _manifest_records(manifest_path, catalog, catalog_sha256)
    catalog_urls = {
        row["artifact_key"]: row.get("url")
        for row in catalog.get("artifacts", [])
        if isinstance(row.get("artifact_key"), str)
    }
    reviews = {}
    for review in data["reviews"]:
        relation_id = review.get("relation_id")
        version_id = review.get("source_version_id")
        checked_keys = review.get("checked_artifact_keys")
        version = versions.get(version_id)
        relation = relations.get(relation_id)
        decision_status = review.get("decision_status")
        reviewed_at = review.get("reviewed_at", data.get("reviewed_at"))
        unbound_source_version = (
            data["schema_version"] == 2
            and version_id is None
            and review.get("source_version_content_hash") is None
        )
        if (
            not isinstance(relation_id, str)
            or relation_id in reviews
            or relation is None
            or decision_status not in {_UNRESOLVED_REVIEW_DECISION, _POSITIVE_REVIEW_DECISION}
            or (
                not unbound_source_version
                and (
                    not isinstance(version_id, str)
                    or version is None
                    or review.get("source_version_content_hash") != version.get("content_hash")
                )
            )
            or review.get("relation_temporal_decision") not in _REVIEWABLE_DECISIONS
            or not isinstance(review.get("review_basis"), str)
            or not review["review_basis"]
            or not isinstance(reviewed_at, str)
            or not isinstance(checked_keys, list)
            or not checked_keys
            or not all(isinstance(key, str) for key in checked_keys)
        ):
            raise ValueError(f"relation temporal review không hợp lệ: {relation_id}")
        checked = []
        for key in checked_keys:
            record = manifest.get(key)
            storage_path = Path(record["storage_path"]) if record is not None else None
            official_source_url = catalog_urls.get(key) or (
                record.get("source_url") if record is not None else None
            )
            if (
                record is None
                or not isinstance(official_source_url, str)
                or storage_path is None
                or not storage_path.is_file()
                or _sha256(storage_path) != record.get("sha256")
            ):
                raise ValueError(f"artifact review không hợp lệ: {relation_id}:{key}")
            checked.append(
                {
                    "artifact_key": key,
                    "artifact_sha256": record["sha256"],
                    "official_source_url": official_source_url,
                    "locator": record["locator"],
                }
            )
        if not any(
            manifest[key].get("artifact_id") == relation.get("artifact_id") for key in checked_keys
        ):
            raise ValueError(f"review chưa kiểm tra artifact nguồn: {relation_id}")
        if decision_status == _POSITIVE_REVIEW_DECISION:
            if relation.get("relation_type") not in _SOURCE_INTERVAL_TYPES:
                raise ValueError(
                    f"interval review cho quan hệ causal cần binding Action: {relation_id}"
                )
            if unbound_source_version or version is None or not isinstance(version_id, str):
                raise ValueError(f"positive interval thiếu source version: {relation_id}")
            if review.get("end_bound_evidence_kind") == "OFFICIAL_DOCUMENT_CESSATION":
                if review.get("ending_artifact_key") not in checked_keys:
                    raise ValueError("cessation interval chưa kiểm raw kết thúc")
                intervals = (source_intervals or {}).get(version_id, ([], None))[0]
                _official_cessation_interval(
                    review,
                    relation,
                    version,
                    manifest,
                    intervals[0] if len(intervals) == 1 else None,
                )
                reviews[relation_id] = review | {
                    "reviewed_at": reviewed_at,
                    "checked_artifacts": checked,
                }
                continue
            artifact_key = review.get("interval_artifact_key")
            record = manifest.get(artifact_key)
            valid_from = review.get("valid_from")
            valid_to = review.get("valid_to")
            if (
                record is None
                or record.get("artifact_id") != relation.get("artifact_id")
                or not isinstance(valid_from, str)
                or not isinstance(valid_to, str)
                or valid_from >= valid_to
                or review.get("effectivity_status_value") != "Hết hiệu lực toàn bộ"
            ):
                raise ValueError(f"positive interval review không hợp lệ: {relation_id}")
            payload = json.loads(Path(record["storage_path"]).read_text(encoding="utf-8"))
            start_raw = _json_value(payload, review.get("start_bound_locator", ""))
            end_raw = _json_value(payload, review.get("end_bound_locator", ""))
            status_raw = _json_value(payload, review.get("effectivity_status_locator", ""))
            if (
                start_raw != review.get("start_bound_raw_value")
                or end_raw != review.get("end_bound_raw_value")
                or status_raw != review.get("effectivity_status_value")
                or not isinstance(start_raw, str)
                or not isinstance(end_raw, str)
                or start_raw.split("T", 1)[0] != valid_from
                or end_raw.split("T", 1)[0] != valid_to
            ):
                raise ValueError(f"positive interval source không khớp: {relation_id}")
        reviews[relation_id] = review | {
            "reviewed_at": reviewed_at,
            "checked_artifacts": checked,
        }
    return reviews


def _classify(
    relation: dict,
    interval_entry: tuple[list[dict], str] | None,
    source_domain: dict | None = None,
) -> str:
    if relation.get("verification_status") == "VERIFIED_ACTION_BACKED_RELATION":
        return "ACTION_PATH_ONLY"
    if (relation.get("processing_scope_evidence") or {}).get(
        "decision"
    ) == "NO_REQUIRED_C1_CONSUMER":
        return "NON_OPERATIVE_PROVENANCE_RELATION"
    relation_type = relation.get("relation_type")
    if (
        relation_type == "REFERENCES"
        and source_domain is not None
        and source_domain.get("labor_domain_eligible") is False
        and source_domain.get("domain_decision")
        in {
            "OUT_OF_SCOPE",
            "OUT_OF_SCOPE_PROVISION_REVIEWED",
        }
    ):
        return "NON_OPERATIVE_PROVENANCE_RELATION"
    if relation_type in _PROVENANCE_TYPES:
        return "NON_OPERATIVE_PROVENANCE_RELATION"
    if relation_type in _SOURCE_INTERVAL_TYPES and not isinstance(
        relation.get("source_version_id"), str
    ):
        return "NON_OPERATIVE_PROVENANCE_RELATION"
    if relation_type in _CAUSAL_TYPES:
        return "NEEDS_VERIFIED_ACTION_BINDING"
    if relation_type not in _SOURCE_INTERVAL_TYPES:
        return "NON_OPERATIVE_PROVENANCE_RELATION"
    if not isinstance(relation.get("source_version_id"), str):
        return "NO_SOURCE_VERSION_BINDING"
    if interval_entry is None:
        return "SOURCE_VERSION_START_UNKNOWN"
    intervals = interval_entry[0]
    if len(intervals) != 1:
        return "SOURCE_VERSION_INTERVAL_CONFLICT"
    interval = intervals[0]
    if interval.get("blocking_transition_candidate_ids"):
        return "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED"
    states = {interval.get("start_bound_state"), interval.get("end_bound_state")}
    if "CONFLICT" in states:
        return "SOURCE_VERSION_INTERVAL_CONFLICT"
    if interval.get("start_bound_state") != "KNOWN" or not isinstance(
        interval.get("valid_from"), str
    ):
        return "SOURCE_VERSION_START_UNKNOWN"
    if interval.get("end_bound_state") == "OPEN_ENDED_VERIFIED":
        if (
            interval.get("valid_to") is not None
            or interval.get("verification_status") != "OPEN_ENDED_VERIFIED"
        ):
            return "SOURCE_VERSION_END_UNKNOWN"
        return "VERIFIED_SOURCE_VERSION_INTERVAL"
    if interval.get("end_bound_state") != "KNOWN" or not isinstance(interval.get("valid_to"), str):
        return "SOURCE_VERSION_END_UNKNOWN"
    if interval["valid_from"] >= interval["valid_to"]:
        raise ValueError(f"interval không dương: {relation['source_version_id']}")
    return "VERIFIED_SOURCE_VERSION_INTERVAL"


def build_relation_intervals(
    catalog_path: str | Path,
    domain_relations_dir: str | Path,
    reconstruction_dir: str | Path,
    promotion_dir: str | Path,
    domain_scope_dir: str | Path,
    domain_boundary_dir: str | Path,
    output_dir: str | Path,
    review_decisions_path: str | Path | None = None,
    source_manifest_path: str | Path | None = None,
    *,
    review_resolution_path: str | Path | None = None,
    transitions_dir: str | Path | None = None,
) -> dict:
    """Phân loại theo thời gian cho mọi quan hệ đã xác minh nguồn theo nguyên tắc đóng khi lỗi."""

    started_at = _utc_now()
    catalog, catalog_sha256 = load_catalog(catalog_path)
    snapshot = catalog["snapshot_cutoff"]
    resolution = (
        load_resolution(
            review_resolution_path,
            snapshot_cutoff=snapshot,
            catalog_sha256=catalog_sha256,
        )
        if review_resolution_path is not None
        else None
    )
    relation_dir = Path(domain_relations_dir)
    reconstruction_dir = Path(reconstruction_dir)
    promotion_dir = Path(promotion_dir)
    scope_dir = Path(domain_scope_dir)
    boundary_dir = Path(domain_boundary_dir)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    relation_run = _verified_run(relation_dir, "domain relations", catalog_sha256, snapshot)
    reconstruction_run = _verified_run(
        reconstruction_dir, "reconstruction", catalog_sha256, snapshot
    )
    promotion_run = _verified_run(promotion_dir, "transition promotion", catalog_sha256, snapshot)
    scope_run = _verified_run(scope_dir, "domain scope", catalog_sha256, snapshot)
    boundary_run = _verified_run(boundary_dir, "domain boundary", catalog_sha256, snapshot)
    checksums = {
        "source_verified_relations": _verified_output(
            relation_dir, relation_run, "source_verified_domain_relations.jsonl"
        ),
        "reconstruction_intervals": _verified_output(
            reconstruction_dir, reconstruction_run, "effectivity_intervals.jsonl"
        ),
        "reconstruction_versions": _verified_output(
            reconstruction_dir, reconstruction_run, "provision_versions.jsonl"
        ),
        "promotion_intervals": _verified_output(
            promotion_dir, promotion_run, "normative_effectivity_intervals.jsonl"
        ),
        "domain_scope_intervals": _verified_output(
            scope_dir, scope_run, "domain_normative_effectivity_intervals.jsonl"
        ),
        "domain_temporal_intervals": _verified_output(
            boundary_dir, boundary_run, "domain_temporal_effectivity_intervals.jsonl"
        ),
        "domain_scope_provisions": _verified_output(
            scope_dir, scope_run, "provision_domain_decisions.jsonl"
        ),
        "domain_boundary_provisions": _verified_output(
            boundary_dir, boundary_run, "boundary_provision_domain_decisions.jsonl"
        ),
    }
    _validate_dependencies(
        relation_run,
        reconstruction_run,
        promotion_run,
        scope_run,
        boundary_run,
        checksums,
    )

    relations = _load_selected(
        relation_dir / "source_verified_domain_relations.jsonl", "relation_id"
    )
    source_domains = _unique_index(
        _load_selected(scope_dir / "provision_domain_decisions.jsonl", "provision_id"),
        "provision_id",
        "source provision domain",
    )
    source_domains.update(
        _unique_index(
            _load_selected(
                boundary_dir / "boundary_provision_domain_decisions.jsonl", "provision_id"
            ),
            "provision_id",
            "boundary provision domain",
        )
    )
    relation_by_id = _unique_index(relations, "relation_id", "source relation")
    source_version_ids = {
        version_id
        for relation in relations
        if isinstance(version_id := relation.get("source_version_id"), str)
    }
    versions = _unique_index(
        _load_selected(
            reconstruction_dir / "provision_versions.jsonl",
            "version_id",
            source_version_ids,
        ),
        "version_id",
        "provision version",
    )
    intervals = _merge_intervals(
        _load_selected(
            reconstruction_dir / "effectivity_intervals.jsonl",
            "version_id",
            source_version_ids,
        ),
        _load_selected(
            promotion_dir / "normative_effectivity_intervals.jsonl",
            "version_id",
            source_version_ids,
        ),
        _load_selected(
            boundary_dir / "domain_temporal_effectivity_intervals.jsonl",
            "version_id",
            source_version_ids,
        ),
    )
    transition_events = {}
    if (
        "transition_provision_transition_candidates.jsonl" in boundary_run.get("inputs", {})
        and transitions_dir is None
    ):
        raise ValueError("relation intervals thiếu transitions cùng lineage của domain boundary")
    if transitions_dir is not None:
        transitions_dir = Path(transitions_dir)
        transition_run = _verified_run(transitions_dir, "transitions", catalog_sha256, snapshot)
        digest = _verified_output(
            transitions_dir, transition_run, "provision_transition_candidates.jsonl"
        )
        _require_inputs(
            boundary_run,
            {"transition_provision_transition_candidates.jsonl": digest},
            "relation transition chain",
        )
        checksums["transition_candidates"] = digest
        for event in _load_selected(
            transitions_dir / "provision_transition_candidates.jsonl", "transition_candidate_id"
        ):
            transition_events.setdefault(event["provision_id"], []).append(event)
        for version_id, (source_intervals, layer) in intervals.items():
            provision_id = versions.get(version_id, {}).get("provision_id")
            for interval in source_intervals:
                interval["blocking_transition_candidate_ids"] = unresolved_transition_ids(
                    interval, transition_events.get(provision_id, [])
                )

    if (review_decisions_path is None) != (source_manifest_path is None):
        raise ValueError("review decisions và source manifest phải được cung cấp cùng nhau")
    reviews = (
        _load_reviews(
            Path(review_decisions_path),
            Path(source_manifest_path),
            catalog,
            catalog_sha256,
            versions,
            relation_by_id,
            intervals,
        )
        if review_decisions_path is not None and source_manifest_path is not None
        else {}
    )
    unknown_review_ids = set(reviews) - set(relation_by_id)
    if unknown_review_ids:
        raise ValueError(f"review relation không tồn tại: {sorted(unknown_review_ids)[:3]}")

    decisions = []
    normative = []
    queue = []
    counts = Counter()
    for relation in sorted(relations, key=lambda row: row["relation_id"]):
        version_id = relation.get("source_version_id")
        if isinstance(version_id, str):
            version = versions.get(version_id)
            if version is None or relation.get("source_version_content_hash") != version.get(
                "content_hash"
            ):
                raise ValueError(f"source version binding không khớp: {relation['relation_id']}")
        interval_entry = intervals.get(version_id) if isinstance(version_id, str) else None
        basis_provision_id = relation.get("legal_basis_provision_id")
        source_domain = (
            source_domains.get(basis_provision_id) if isinstance(basis_provision_id, str) else None
        )
        decision = _classify(relation, interval_entry, source_domain)
        source_decision = decision
        source_intervals = interval_entry[0] if interval_entry is not None else []
        interval = source_intervals[0] if len(source_intervals) == 1 else None
        interval_layer = interval_entry[1] if interval_entry is not None else None
        eligible = decision == "VERIFIED_SOURCE_VERSION_INTERVAL"
        review = reviews.get(relation["relation_id"])
        if review is not None and review.get("relation_temporal_decision") != source_decision:
            raise ValueError(f"review temporal decision đã cũ: {relation['relation_id']}")
        if review is not None and review["decision_status"] == _POSITIVE_REVIEW_DECISION:
            if review.get("end_bound_evidence_kind") == "OFFICIAL_DOCUMENT_CESSATION" and (
                interval is None
                or interval.get("start_bound_state") != "KNOWN"
                or interval.get("valid_from") != review.get("valid_from")
                or interval.get("end_bound_state") != "UNKNOWN"
            ):
                raise ValueError("cessation review không khớp biên bắt đầu đã xác minh")
            source_provision_id = (
                versions.get(version_id, {}).get("provision_id")
                if isinstance(version_id, str)
                else None
            )
            if unresolved_transition_ids(
                review,
                transition_events.get(source_provision_id, [])
                if isinstance(source_provision_id, str)
                else [],
            ):
                raise ValueError(
                    f"review không đóng được chuỗi transition chưa phân giải: {relation['relation_id']}"
                )
            decision = "VERIFIED_SOURCE_VERSION_INTERVAL"
            eligible = True
            interval = {
                "interval_id": None,
                "valid_from": review["valid_from"],
                "valid_to": review["valid_to"],
                "start_bound_state": "KNOWN",
                "end_bound_state": "KNOWN",
            }
            source_intervals = [interval]
            interval_layer = "DIRECT_OFFICIAL_RELATION_REVIEW"
        review_status = (
            "REVIEWED_VERIFIED"
            if review is not None and review["decision_status"] == _POSITIVE_REVIEW_DECISION
            else "REVIEWED_UNRESOLVED"
            if review is not None
            else "UNREVIEWED"
            if decision in _REVIEWABLE_DECISIONS
            else "NOT_APPLICABLE"
        )
        temporal = {
            "source_provision_domain_decision": (source_domain or {}).get("domain_decision"),
            "source_provision_labor_domain_eligible": (source_domain or {}).get(
                "labor_domain_eligible"
            ),
            "relation_interval_decision_id": _stable_id(
                "relation-interval-decision", relation["relation_id"], decision
            ),
            "source_relation_temporal_decision": source_decision,
            "relation_temporal_decision": decision,
            "source_interval_id": interval.get("interval_id") if interval else None,
            "source_interval_ids": [
                row["interval_id"] for row in source_intervals if row.get("interval_id")
            ],
            "source_interval_layer": interval_layer,
            "valid_from": interval.get("valid_from") if eligible and interval else None,
            "valid_to": interval.get("valid_to") if eligible and interval else None,
            "start_bound_state": "KNOWN" if eligible else "UNKNOWN",
            "end_bound_state": (
                interval.get("end_bound_state", "UNKNOWN") if eligible and interval else "UNKNOWN"
            ),
            "source_interval_start_bound_state": (
                interval.get("start_bound_state") if interval else "UNKNOWN"
            ),
            "source_interval_end_bound_state": (
                interval.get("end_bound_state") if interval else "UNKNOWN"
            ),
            "review_status": review_status,
            "temporal_review": review,
            "unresolved_review": (
                review
                if review is not None and review["decision_status"] == _UNRESOLVED_REVIEW_DECISION
                else None
            ),
            "normative_graph_eligible": eligible,
            "blocking_transition_candidate_ids": interval.get(
                "blocking_transition_candidate_ids", []
            )
            if interval
            else [],
        }
        row = relation | temporal
        decisions.append(row)
        counts[f"relation_temporal_decision:{decision}"] += 1
        counts[f"relation_type:{relation.get('relation_type')}"] += 1
        counts[f"review_status:{review_status}"] += 1
        counts["relations_with_source_version"] += isinstance(version_id, str)
        if relation.get("relation_type") == "DETAILS_OR_GUIDES":
            counts["details_or_guides_review_batch_total"] += 1
            if eligible or review_status in {"REVIEWED_VERIFIED", "REVIEWED_UNRESOLVED"}:
                counts["details_or_guides_review_batch_reviewed_or_verified"] += 1
            else:
                counts["details_or_guides_review_batch_unreviewed"] += 1
        if eligible:
            normative.append(
                row
                | {
                    "source_verification_status": relation.get("verification_status"),
                    "temporal_verification_status": "VERIFIED_SOURCE_VERSION_INTERVAL",
                }
            )
        elif decision in _REVIEWABLE_DECISIONS:
            version = versions.get(version_id) if isinstance(version_id, str) else None
            priority = (
                "CRITICAL"
                if decision == "SOURCE_VERSION_INTERVAL_CONFLICT"
                else "HIGH"
                if decision
                in {
                    "NEEDS_VERIFIED_ACTION_BINDING",
                    "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED",
                    "SOURCE_VERSION_START_UNKNOWN",
                }
                else "NORMAL"
            )
            queue.append(
                row
                | {
                    "source_version_content_hash": (
                        version.get("content_hash") if version is not None else None
                    ),
                    "manual_review_priority": priority,
                    "manual_review_focus": {
                        "NEEDS_VERIFIED_ACTION_BINDING": "VERIFIED_LEGISLATIVE_ACTION",
                        "SOURCE_VERSION_TRANSITION_CHAIN_UNRESOLVED": "RESOLVE_SOURCE_TRANSITION_CHAIN",
                        "SOURCE_VERSION_END_UNKNOWN": "DIRECT_OFFICIAL_END_BOUND",
                        "SOURCE_VERSION_START_UNKNOWN": "DIRECT_OFFICIAL_START_BOUND",
                        "SOURCE_VERSION_INTERVAL_CONFLICT": "CONFLICTING_SOURCE_INTERVALS",
                        "NO_SOURCE_VERSION_BINDING": "UNIQUE_SOURCE_VERSION_BINDING",
                    }[decision],
                }
            )

    priority_order = {"CRITICAL": 0, "HIGH": 1, "NORMAL": 2}
    queue.sort(
        key=lambda row: (
            row["review_status"] != "UNREVIEWED",
            priority_order[row["manual_review_priority"]],
            row["relation_id"],
        )
    )

    if set(reviews) - {
        row["relation_id"] for row in queue + normative if row.get("temporal_review") is not None
    }:
        raise ValueError("review chỉ được phép áp dụng cho relation temporal chưa giải quyết")
    if resolution is not None:
        try:
            apply_owned_resolutions(
                decisions,
                resolution,
                "relation_intervals",
                case_fields={"RELATION_TEMPORAL": ("relation_id",)},
                positive_predicates={
                    "RELATION_TEMPORAL": lambda row: row.get("normative_graph_eligible") is True
                },
                case_types={"RELATION_TEMPORAL"},
            )
        except ReviewResolutionError as error:
            raise ValueError(str(error)) from error
        queue_by_id = {row["relation_id"]: row for row in queue}
        for row in decisions:
            if not isinstance(row.get("review_case_id"), str):
                continue
            final_decision = row.get("final_decision")
            if final_decision != "VERIFIED_INTERVAL_OR_ACTION":
                row["relation_temporal_decision"] = final_decision
                row["normative_graph_eligible"] = False
                queue_row = queue_by_id.get(row["relation_id"])
                if queue_row is None:
                    queue_row = row | {
                        "source_version_content_hash": row.get("source_version_content_hash"),
                        "manual_review_priority": "NORMAL",
                        "manual_review_focus": "REVIEW_RESOLUTION",
                    }
                    queue.append(queue_row)
                    queue_by_id[row["relation_id"]] = queue_row
                else:
                    queue_row.update(row)
            elif row["relation_id"] in queue_by_id:
                queue_by_id[row["relation_id"]].update(row)
        normative = [row for row in decisions if row.get("normative_graph_eligible") is True]
        counts["review_resolution_applied"] = sum(
            isinstance(row.get("review_case_id"), str) for row in decisions
        )
    output_rows = {
        "relation_interval_decisions.jsonl": decisions,
        "normative_domain_relations.jsonl": normative,
        "relation_temporal_review_queue.jsonl": queue,
    }
    _atomic_outputs(output_dir, output_rows)
    counts.update(
        {
            "source_verified_relations": len(relations),
            "relation_interval_decisions": len(decisions),
            "normative_domain_relations": len(normative),
            "relation_temporal_review_queue": len(queue),
            "relations_without_source_version": len(relations)
            - counts["relations_with_source_version"],
            "reviewed_unresolved": counts["review_status:REVIEWED_UNRESOLVED"],
            "unreviewed": counts["review_status:UNREVIEWED"],
        }
    )
    inputs = dict(sorted(checksums.items()))
    if review_decisions_path is not None and source_manifest_path is not None:
        inputs["relation_temporal_reviews.json"] = _sha256(Path(review_decisions_path))
        inputs["source_manifest.json"] = _sha256(Path(source_manifest_path))
    run = {
        "schema_version": 1,
        "relation_interval_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": snapshot,
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "inputs": dict(sorted(inputs.items())),
        "status": "SUCCEEDED",
        "counts": dict(sorted(counts.items())),
        "started_at": started_at,
        "ended_at": _utc_now(),
        "output_sha256": {name: _sha256(output_dir / name) for name in _OUTPUTS},
    }
    if resolution is not None:
        run["inputs"]["review_resolution"] = {
            "path": resolution.path.as_posix(),
            "sha256": resolution.sha256,
        }
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(output_dir / "run.json")
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("domain_relations_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("promotion_dir")
    parser.add_argument("domain_scope_dir")
    parser.add_argument("domain_boundary_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--review-decisions")
    parser.add_argument("--source-manifest")
    parser.add_argument("--review-resolution")
    parser.add_argument("--transitions-dir")
    args = parser.parse_args(argv)
    try:
        result = build_relation_intervals(
            args.catalog,
            args.domain_relations_dir,
            args.reconstruction_dir,
            args.promotion_dir,
            args.domain_scope_dir,
            args.domain_boundary_dir,
            args.output_dir,
            args.review_decisions,
            args.source_manifest,
            review_resolution_path=args.review_resolution,
            transitions_dir=args.transitions_dir,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
