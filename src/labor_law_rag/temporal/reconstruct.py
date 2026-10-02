"""Hiện thực hóa các phiên bản pháp lý ứng viên mà không thăng hạng hiệu lực pháp lý chưa phân giải."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.cross_document.adjudication import _disk_jsonl_index
from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line
from labor_law_rag.temporal.action_coverage import (
    _load_jsonl as _load_coverage_jsonl,
)
from labor_law_rag.temporal.action_coverage import (
    _provision_scopes,
    _unresolved_scope,
    _version_ids_by_scope,
)
from labor_law_rag.temporal.reconciliation_gate import reconciliation_gate
from labor_law_rag.temporal.review_resolution import (
    ReviewResolutionError,
    apply_owned_resolutions,
    load_resolution,
)


class ReconstructionError(ValueError):
    """Không thể tái dựng an toàn ảnh chụp ứng viên đã được phán quyết."""


class _DiskActionRows:
    """Giữ action đã join trên đĩa và giải mã từng dòng khi consumer duyệt."""

    def __init__(self, directory: Path) -> None:
        self._directory = tempfile.TemporaryDirectory(
            prefix="labor-law-rag-actions-", dir=directory
        )
        self._path = Path(self._directory.name) / "actions.sqlite3"
        self._writer = sqlite3.connect(self._path)
        self._writer.execute("PRAGMA journal_mode = OFF")
        self._writer.execute("PRAGMA synchronous = OFF")
        self._writer.execute("PRAGMA temp_store = FILE")
        self._writer.execute("PRAGMA cache_size = -8192")
        self._writer.execute("PRAGMA mmap_size = 0")
        self._writer.execute(
            "CREATE TABLE actions ("
            "sequence INTEGER PRIMARY KEY, item TEXT NOT NULL, decision TEXT NOT NULL"
            ")"
        )
        self._count = 0

    def append(self, item: str, decision: str) -> None:
        self._writer.execute("INSERT INTO actions(item, decision) VALUES (?, ?)", (item, decision))
        self._count += 1

    def __len__(self) -> int:
        return self._count

    def __iter__(self):
        self._finish()
        connection = sqlite3.connect(self._path)
        try:
            for item, decision in connection.execute(
                "SELECT item, decision FROM actions ORDER BY sequence"
            ):
                yield json.loads(item), json.loads(decision)
        finally:
            connection.close()

    def _finish(self) -> None:
        if self._writer is not None:
            self._writer.commit()
            self._writer.close()
            self._writer = None

    def close(self) -> None:
        self._finish()
        self._directory.cleanup()


_OUTPUTS = (
    "provision_identities.jsonl",
    "provision_versions.jsonl",
    "document_effectivity.jsonl",
    "effectivity_intervals.jsonl",
    "legislative_actions.jsonl",
    "relations.jsonl",
)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _provision_id(node_candidate_id: str | None) -> str | None:
    return _stable_id("provision", node_candidate_id) if node_candidate_id else None


def _summarize_effectivity(bucket: dict) -> dict:
    decisions = Counter(bucket["decisions"])
    verified_dates = sorted(bucket["verified_dates"])
    unresolved = decisions["CONFLICT"] + decisions["NEEDS_SOURCE"]
    if len(verified_dates) > 1:
        status = "CONFLICT_MULTIPLE_VERIFIED_DATES"
    elif decisions["CONFLICT"]:
        status = "CONFLICT_SOURCE_DECISIONS"
    elif len(verified_dates) == 1 and not unresolved:
        status = "VERIFIED_UNIQUE_SOURCE_DATE"
    elif len(verified_dates) == 1:
        status = "PARTIAL_VERIFIED_SOURCE_DATE"
    else:
        status = "UNRESOLVED"
    return {
        "reconciliation_status": status,
        "decisions": dict(sorted(decisions.items())),
        "verified_dates": verified_dates,
        "candidate_count": sum(decisions.values()),
    }


def _load_adjudicated_candidates(adjudication_dir: Path) -> tuple[dict, _DiskActionRows, int]:
    effectivity: dict[str, dict] = defaultdict(
        lambda: {"decisions": [], "verified_dates": set(), "evidence": []}
    )
    actions = _DiskActionRows(adjudication_dir)
    decisions_path = adjudication_dir / "adjudications.jsonl"
    try:
        with (
            _disk_jsonl_index(
                decisions_path, "adjudication", "subject_id", ReconstructionError
            ) as (decisions, decision_count),
            (adjudication_dir / "priority_review_queue.jsonl").open(encoding="utf-8") as file,
        ):
            for line in file:
                item = json.loads(line)
                indexed = decisions.execute(
                    "SELECT payload FROM records WHERE key = ?", (item["subject_id"],)
                ).fetchone()
                decision = json.loads(indexed[0]) if indexed is not None else None
                if decision is None:
                    raise ReconstructionError(f"missing adjudication: {item['subject_id']}")
                if item["subject_type"] == "EFFECTIVITY_CANDIDATE":
                    document_id = item["asserting_document"]["document_id"]
                    bucket = effectivity[document_id]
                    bucket["decisions"].append(decision["decision"])
                    if decision["decision"] == "VERIFIED":
                        normalized = item.get("date_normalized_candidate")
                        if not normalized:
                            raise ReconstructionError(
                                f"VERIFIED effectivity has no source date: {item['subject_id']}"
                            )
                        bucket["verified_dates"].add(normalized)
                        bucket["evidence"].append(
                            {
                                "adjudication_id": decision["adjudication_id"],
                                "asserting_node_candidate_id": item["asserting_node_candidate_id"],
                                "date": normalized,
                                "review_rule": decision.get("review_rule"),
                                "artifact_id": decision["review_evidence"]["artifact_id"],
                                "artifact_locator": decision["review_evidence"]["artifact_locator"],
                                "source_span_start": decision["review_evidence"][
                                    "source_span_start"
                                ],
                                "source_span_end": decision["review_evidence"]["source_span_end"],
                            }
                        )
                elif (
                    item["subject_type"] == "LEGISLATIVE_ACTION_CANDIDATE"
                    and decision["decision"] == "VERIFIED"
                ):
                    actions.append(line, indexed[0])
    except BaseException:
        actions.close()
        raise
    return effectivity, actions, decision_count


_COMPOSED_VERSION_KIND = "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"
_COMPOSABLE_NODE_TYPES = frozenset({"ARTICLE", "CLAUSE", "POINT"})
_MAX_COMPOSED_CHARACTERS = 200_000


def _labelled_content(node: dict) -> str:
    """Khôi phục nhãn khoản/điểm mà structural parser đã tách khỏi direct_content."""
    text = node.get("direct_content") or ""
    label = node.get("label_raw")
    if not text or not label:
        return text
    if node["node_type"] == "CLAUSE":
        return f"{label}. {text}"
    if node["node_type"] == "POINT":
        return f"{label}) {text}"
    return text


def _effectivity_bounds(summary: dict | None) -> tuple[str | None, str, str | None, str]:
    if summary and summary["reconciliation_status"] == "VERIFIED_UNIQUE_SOURCE_DATE":
        return (
            summary["verified_dates"][0],
            "KNOWN",
            _provision_id(summary["evidence"][0]["asserting_node_candidate_id"]),
            "PARTIAL_START_VERIFIED_END_UNKNOWN",
        )
    if summary and summary["reconciliation_status"].startswith("CONFLICT"):
        return None, "CONFLICT", None, "CONFLICT"
    return None, "UNKNOWN", None, "UNKNOWN"


def _metadata_effectivity(
    document: dict | None, summary: dict | None, snapshot_cutoff: str
) -> dict | None:
    """Dùng metadata hiệu lực chính thức khi candidate không có ngày mâu thuẫn."""
    if document is None:
        return None
    valid_from = document.get("effective_from")
    status = document.get("effectivity_status_raw")
    valid_to = document.get("effective_to")
    artifact_id = document.get("artifact_id")
    if not isinstance(valid_from, str) or not isinstance(artifact_id, str):
        return None
    if status == "Hết hiệu lực một phần":
        valid_to = None
    verified_dates = (summary or {}).get("verified_dates") or []
    if (
        verified_dates
        and (len(verified_dates) != 1 or verified_dates[0] != valid_from)
        and not (status in {"Còn hiệu lực", "Hết hiệu lực một phần"} and valid_to is None)
        and not (
            status == "Hết hiệu lực toàn bộ" and isinstance(valid_to, str) and valid_to > valid_from
        )
    ):
        return None
    if (summary or {}).get("reconciliation_status", "").startswith("CONFLICT"):
        return None
    start_locator = "$.data.effFrom"
    status_locator = "$.data.effStatus.name"
    result = {
        "valid_from": valid_from,
        "bound_scope": "DOCUMENT",
        "start_bound_state": "KNOWN",
        "start_bound_source": "VBPL_OFFICIAL_EFFECTIVE_FROM_ASSERTION",
        "start_bound_assertion_id": _stable_id("assertion", artifact_id, start_locator),
        "start_bound_artifact_id": artifact_id,
        "start_bound_artifact_locator": start_locator,
        "end_bound_state": "UNKNOWN",
        "verification_status": "PARTIAL_START_VERIFIED_END_UNKNOWN",
        "snapshot_eligibility": {
            "Còn hiệu lực": "ELIGIBLE_BY_OFFICIAL_STATUS",
            "Hết hiệu lực một phần": "PARTIAL_BY_OFFICIAL_STATUS",
            "Hết hiệu lực toàn bộ": "INELIGIBLE_BY_OFFICIAL_STATUS",
            "Ngưng hiệu lực": "INELIGIBLE_BY_OFFICIAL_STATUS",
            "Không còn phù hợp": "INELIGIBLE_BY_OFFICIAL_STATUS",
        }.get(status, "UNKNOWN"),
    }
    if not isinstance(valid_to, str) or valid_to <= valid_from:
        return result | {"valid_to": None}
    if status == "Còn hiệu lực" and valid_to <= snapshot_cutoff:
        return result | {"valid_to": None}
    end_locator = "$.data.effTo"
    status_assertion_id = _stable_id("assertion", artifact_id, status_locator)
    return result | {
        "valid_to": valid_to,
        "end_bound_state": "KNOWN",
        "verification_status": "VERIFIED_BOUNDED_OFFICIAL_DOCUMENT_EXPIRY",
        "end_bound_source": "VBPL_OFFICIAL_EFFECTIVE_TO_ASSERTION",
        "end_bound_assertion_id": _stable_id("assertion", artifact_id, end_locator),
        "end_bound_artifact_id": artifact_id,
        "end_bound_artifact_locator": end_locator,
        "end_bound_status_assertion_id": status_assertion_id,
        "end_bound_status_artifact_locator": status_locator,
    }


def _partial_document_open_ended(
    document: dict | None,
    version: dict,
    interval: dict,
    coverage: dict | None,
    snapshot_cutoff: str,
) -> dict | None:
    """Mở biên cho phần không bị tác động sau khi coverage Action đã hoàn tất."""
    if (
        document is None
        or document.get("effectivity_status_raw") != "Hết hiệu lực một phần"
        or not isinstance(coverage, dict)
        or coverage.get("coverage_status") != "COMPLETE"
        or coverage.get("snapshot_cutoff") != snapshot_cutoff
        or coverage.get("coverage_basis") != "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT"
        or not isinstance(coverage.get("coverage_certificate_id"), str)
        or not isinstance(coverage.get("source_artifact_ids"), list)
        or document.get("artifact_id") not in coverage["source_artifact_ids"]
        or not isinstance(coverage.get("verified_action_ids"), list)
        or not coverage["verified_action_ids"]
        or not isinstance(coverage.get("affected_version_ids"), list)
        or not coverage["affected_version_ids"]
        or version.get("version_id") in coverage["affected_version_ids"]
        or version.get("artifact_id") != document.get("artifact_id")
        or interval.get("end_bound_state") != "UNKNOWN"
        or interval.get("valid_to") is not None
        or not isinstance(interval.get("valid_from"), str)
        or interval["valid_from"] >= snapshot_cutoff
        or not isinstance(document.get("artifact_locator"), str)
    ):
        return None
    unresolved_ids = coverage.get("unresolved_action_candidate_ids", [])
    unresolved_scopes = coverage.get("unresolved_action_scopes", [])
    if (
        not isinstance(unresolved_ids, list)
        or not all(isinstance(value, str) for value in unresolved_ids)
        or not isinstance(unresolved_scopes, list)
        or len(unresolved_scopes) != len(set(unresolved_ids))
        or {item.get("action_candidate_id") for item in unresolved_scopes if isinstance(item, dict)}
        != set(unresolved_ids)
    ):
        return None
    blocked_version_ids = {
        version_id
        for item in unresolved_scopes
        for version_id in item.get("blocked_version_ids", [])
        if isinstance(item, dict) and isinstance(version_id, str)
    }
    if version.get("version_id") in blocked_version_ids:
        return None
    artifact_id = document["artifact_id"]
    status_locator = "$.data.effStatus.name"
    status_assertion_id = _stable_id("assertion", artifact_id, status_locator)
    return interval | {
        "end_bound_state": "OPEN_ENDED_VERIFIED",
        "verification_status": "OPEN_ENDED_VERIFIED",
        "end_bound_source": "VBPL_OFFICIAL_EFFECTIVITY_STATUS_ASSERTION",
        "end_bound_assertion_id": status_assertion_id,
        "end_bound_artifact_id": artifact_id,
        "end_bound_artifact_locator": status_locator,
        "closure_basis": coverage["coverage_basis"],
        "closure_verified_through": snapshot_cutoff,
        "closure_certificate_id": coverage["coverage_certificate_id"],
        "closure_action_ids": sorted(coverage["verified_action_ids"]),
    }


def _validated_coverage_scope_inputs(
    path: Path, snapshot_cutoff: str
) -> tuple[dict, dict, list[dict], list[dict]]:
    """Đọc lại đúng các đầu vào đã sinh certificate để kiểm chứng scope."""
    run_path = path.parent / "action_coverage_run.json"
    try:
        run = json.loads(run_path.read_text(encoding="utf-8"))
        records = run["scope_source_records"]
        outputs = run["output_sha256"]
        inputs = run["inputs"]
        if (
            run.get("status") != "SUCCEEDED"
            or run.get("snapshot_cutoff") != snapshot_cutoff
            or outputs.get("action_coverage.jsonl") != _sha256(path)
        ):
            raise ValueError
        source_paths = {}
        input_keys = {
            "provision_identities": "reconstruction_provision_identities",
            "provision_versions": "reconstruction_provision_versions",
            "provision_targets": "provision_targets",
        }
        for key, input_key in input_keys.items():
            record = records.get(key)
            if (
                not isinstance(record, dict)
                or not isinstance(record.get("path"), str)
                or not _sha256_value(record.get("sha256"))
                or inputs.get(input_key) != record["sha256"]
            ):
                raise ValueError
            source_path = Path(record["path"])
            if not source_path.is_file() or _sha256(source_path) != record["sha256"]:
                raise ValueError
            source_paths[key] = source_path
        identity_path = source_paths["provision_identities"]
        version_path = source_paths["provision_versions"]
        target_path = source_paths["provision_targets"]
        if identity_path.parent != version_path.parent:
            raise ValueError
        scopes = _provision_scopes(identity_path.parent)
        versions_by_scope = _version_ids_by_scope(identity_path.parent)
        version_rows = _load_coverage_jsonl(version_path)
        target_rows = _load_coverage_jsonl(target_path)
        return scopes, versions_by_scope, version_rows, target_rows
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise ReconstructionError(
            "action coverage COMPLETE không bind được đầu vào để kiểm chứng scope"
        ) from error


def _validate_scoped_action_coverage(
    row: dict,
    path: Path,
    snapshot_cutoff: str,
    line_number: int,
) -> None:
    unresolved_ids = row.get("unresolved_action_candidate_ids")
    scopes = row.get("unresolved_action_scopes")
    if not isinstance(unresolved_ids, list) or not all(
        isinstance(value, str) and value for value in unresolved_ids
    ):
        raise ReconstructionError(
            f"action coverage COMPLETE unresolved IDs không hợp lệ tại dòng {line_number}"
        )
    if not unresolved_ids:
        return
    if (
        not isinstance(scopes, list)
        or len(scopes) != len(unresolved_ids)
        or len(set(unresolved_ids)) != len(unresolved_ids)
        or not all(isinstance(item, dict) for item in scopes)
    ):
        raise ReconstructionError(
            f"action coverage COMPLETE còn candidate chưa giải quyết tại dòng {line_number}"
        )
    provision_scopes, versions_by_scope, version_rows, target_rows = (
        _validated_coverage_scope_inputs(path, snapshot_cutoff)
    )
    by_action = {}
    for target in target_rows:
        action_id = target.get("source_action_candidate_id")
        document_id = target.get("target_document_id")
        if isinstance(action_id, str) and isinstance(document_id, str):
            by_action.setdefault((document_id, action_id), []).append(target)
    observed = set()
    for scope in scopes:
        action_id = scope.get("action_candidate_id")
        if not isinstance(action_id, str) or action_id in observed:
            raise ReconstructionError(
                f"action coverage COMPLETE unresolved scope trùng/thiếu tại dòng {line_number}"
            )
        observed.add(action_id)
        targets = by_action.get((row["document_id"], action_id), [])
        if len(targets) != 1:
            raise ReconstructionError(
                f"action coverage COMPLETE unresolved scope thiếu target nguồn tại dòng {line_number}"
            )
        expected = _unresolved_scope(
            targets[0],
            row["document_id"],
            provision_scopes,
            versions_by_scope,
            version_rows,
        )
        if expected != scope:
            raise ReconstructionError(
                f"action coverage COMPLETE unresolved scope không khớp nguồn tại dòng {line_number}"
            )
    if observed != set(unresolved_ids):
        raise ReconstructionError(
            f"action coverage COMPLETE unresolved scope thiếu candidate tại dòng {line_number}"
        )


def _load_action_coverage(
    path: Path | None, snapshot_cutoff: str
) -> tuple[dict[str, dict], str | None]:
    """Đọc chứng chỉ coverage đã review; không suy coverage từ hàng Action vắng mặt."""
    if path is None:
        return {}, None
    coverage: dict[str, dict] = {}
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ReconstructionError(
                    f"action coverage không phải object tại dòng {line_number}"
                )
            document_id = row.get("document_id")
            if not isinstance(document_id, str) or document_id in coverage:
                raise ReconstructionError(
                    f"action coverage document_id trùng/thiếu tại dòng {line_number}"
                )
            if row.get("snapshot_cutoff") != snapshot_cutoff:
                raise ReconstructionError(f"action coverage khác snapshot tại dòng {line_number}")
            if row.get("coverage_status") not in {"COMPLETE", "INCOMPLETE", "CONFLICT"}:
                raise ReconstructionError(
                    f"action coverage status không hợp lệ tại dòng {line_number}"
                )
            row.pop("_unresolved_action_scopes_validated", None)
            if row.get("coverage_status") == "COMPLETE":
                required = (
                    "coverage_basis",
                    "coverage_certificate_id",
                    "source_artifact_ids",
                    "verified_action_ids",
                    "unresolved_action_candidate_ids",
                    "affected_version_ids",
                )
                if any(key not in row for key in required):
                    raise ReconstructionError(
                        f"action coverage COMPLETE thiếu trường tại dòng {line_number}"
                    )
                if row["coverage_basis"] != "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT":
                    raise ReconstructionError(
                        f"action coverage basis không hợp lệ tại dòng {line_number}"
                    )
                for key in ("source_artifact_ids", "verified_action_ids", "affected_version_ids"):
                    if not isinstance(row[key], list) or not all(
                        isinstance(value, str) for value in row[key]
                    ):
                        raise ReconstructionError(
                            f"action coverage {key} không hợp lệ tại dòng {line_number}"
                        )
                _validate_scoped_action_coverage(
                    row,
                    path,
                    snapshot_cutoff,
                    line_number,
                )
                row["_unresolved_action_scopes_validated"] = True
                if not row["verified_action_ids"]:
                    raise ReconstructionError(
                        f"action coverage COMPLETE thiếu Action xác minh tại dòng {line_number}"
                    )
                if not row["affected_version_ids"]:
                    raise ReconstructionError(
                        f"action coverage COMPLETE thiếu version bị tác động tại dòng {line_number}"
                    )
            else:
                unresolved_ids = row.get("unresolved_action_candidate_ids")
                if isinstance(unresolved_ids, list) and unresolved_ids:
                    try:
                        _validate_scoped_action_coverage(
                            row,
                            path,
                            snapshot_cutoff,
                            line_number,
                        )
                    except ReconstructionError:
                        pass
                    else:
                        row["_unresolved_action_scopes_validated"] = True
            coverage[document_id] = row
    return coverage, _sha256(path)


def _identity_documents(identity_dir: Path) -> dict[str, dict]:
    documents = {}
    with (identity_dir / "documents.jsonl").open(encoding="utf-8") as source:
        for line in source:
            document = json.loads(line)
            document_id = document.get("document_id")
            if not isinstance(document_id, str):
                raise ReconstructionError(f"identity document is missing: {document_id}")
            current = documents.get(document_id)
            if current is None or document.get("is_canonical") is True:
                documents[document_id] = document
    return documents


def _sha256_value(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _source_role(document: dict) -> str:
    """Phân biệt văn bản quy phạm với văn bản hợp nhất và bản dịch theo loại nguồn."""
    document_type = document.get("type_raw")
    if document_type == "Văn bản hợp nhất":
        return "CONSOLIDATED_TEXT"
    if document_type == "Bản dịch văn bản":
        return "SOURCE_REFERENCE_ONLY"
    if isinstance(document_type, str) and document_type.strip():
        return "NORMATIVE_DOCUMENT"
    return "UNKNOWN"


def _official_status_assertion(
    document: dict | None,
    document_id: str,
    artifact_metadata_by_id: dict[str, dict] | None,
) -> dict | None:
    status = document.get("effectivity_status_raw") if document else None
    document_artifact_id = document.get("artifact_id") if document else None
    if (
        not isinstance(status, str)
        or not status.strip()
        or not isinstance(document_id, str)
        or document.get("document_id") != document_id
        or not isinstance(document_artifact_id, str)
    ):
        return None
    role = _source_role(document)
    artifact_metadata = (artifact_metadata_by_id or {}).get(document_artifact_id, {})
    artifact_sha256 = artifact_metadata.get("sha256")
    if not _sha256_value(artifact_sha256):
        return None
    assertion = {
        "status_raw": status,
        "assertion_id": _stable_id("assertion", document_artifact_id, "$.data.effStatus.name"),
        "document_id": document_id,
        "artifact_id": document_artifact_id,
        "artifact_locator": "$.data.effStatus.name",
        "bound_scope": "DOCUMENT",
        "observed_at": artifact_metadata.get("retrieved_at"),
        "source_role": role,
        "artifact_sha256": artifact_sha256,
    }
    if "source_updated_at" in artifact_metadata:
        assertion["source_updated_at"] = artifact_metadata["source_updated_at"]
        assertion["source_updated_at_locator"] = "$.data.updatedDate"
    return assertion


def _structure_artifact_hashes(
    structure_dir: Path,
    catalog: dict,
    catalog_sha256: str,
    artifact_metadata_by_id: dict[str, dict] | None = None,
    additional_artifact_ids: set[str] | None = None,
) -> dict[str, str]:
    """Lấy checksum artifact từ manifest đã được run cấu trúc khóa lại."""
    try:
        run = json.loads((structure_dir / "run.json").read_text(encoding="utf-8"))
        if not isinstance(run, dict) or not isinstance(run.get("output_sha256"), dict):
            return {}
        manifest_path = Path(run["manifest_path"])
        if (
            run.get("status") != "SUCCEEDED"
            or run.get("catalog_sha256") != catalog_sha256
            or not _sha256_value(run.get("manifest_sha256"))
            or _sha256(manifest_path) != run["manifest_sha256"]
            or not _sha256_value(run.get("output_sha256", {}).get("structure_candidates.jsonl"))
            or _sha256(structure_dir / "structure_candidates.jsonl")
            != run["output_sha256"]["structure_candidates.jsonl"]
        ):
            return {}
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            not isinstance(manifest, dict)
            or manifest.get("snapshot_cutoff") != catalog.get("snapshot_cutoff")
            or not isinstance(manifest.get("artifacts"), list)
        ):
            return {}
        latest = {
            (item.get("artifact_key"), item.get("source_url")): item
            for item in manifest["artifacts"]
            if isinstance(item, dict)
        }
        used_artifact_ids = set()
        with (structure_dir / "structure_candidates.jsonl").open(encoding="utf-8") as source:
            for line in source:
                row = json.loads(line)
                artifact_id = row.get("artifact_id")
                if isinstance(artifact_id, str):
                    used_artifact_ids.add(artifact_id)
        used_artifact_ids.update(
            artifact_id
            for artifact_id in additional_artifact_ids or set()
            if isinstance(artifact_id, str)
        )
        hashes = {}
        ambiguous = set()
        for artifact in catalog.get("artifacts", []):
            record = latest.get((artifact.get("artifact_key"), artifact.get("url")))
            if (
                not isinstance(record, dict)
                or record.get("quality_status") != "PASSED"
                or record.get("artifact_id") not in used_artifact_ids
                or not isinstance(record.get("artifact_id"), str)
                or not _sha256_value(record.get("sha256"))
            ):
                continue
            artifact_path = Path(record.get("storage_path", ""))
            try:
                if not artifact_path.is_file() or type(record.get("byte_size")) is not int:
                    continue
                raw_bytes = artifact_path.read_bytes()
                if (
                    len(raw_bytes) != record["byte_size"]
                    or hashlib.sha256(raw_bytes).hexdigest() != record["sha256"]
                ):
                    continue
            except OSError:
                continue
            source_updated_at = None
            has_source_updated_at = False
            try:
                payload = json.loads(raw_bytes)
                data = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(data, dict) and "updatedDate" in data:
                    source_updated_at = data["updatedDate"]
                    has_source_updated_at = True
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            artifact_id = record["artifact_id"]
            previous = hashes.get(artifact_id)
            if previous is not None and previous != record["sha256"]:
                hashes.pop(artifact_id)
                if artifact_metadata_by_id is not None:
                    artifact_metadata_by_id.pop(artifact_id, None)
                ambiguous.add(artifact_id)
            elif artifact_id not in ambiguous:
                hashes[artifact_id] = record["sha256"]
                if artifact_metadata_by_id is not None:
                    retrieved_at = record.get("retrieved_at")
                    try:
                        if isinstance(retrieved_at, str):
                            datetime.fromisoformat(retrieved_at)
                        else:
                            retrieved_at = None
                    except ValueError:
                        retrieved_at = None
                    metadata = artifact_metadata_by_id.get(artifact_id)
                    current_metadata = {
                        "sha256": record["sha256"],
                        "retrieved_at": retrieved_at,
                    }
                    if has_source_updated_at:
                        current_metadata.update(
                            {
                                "source_updated_at": source_updated_at,
                                "source_updated_at_locator": "$.data.updatedDate",
                            }
                        )
                    if metadata:
                        for key in (
                            "retrieved_at",
                            "source_updated_at",
                            "source_updated_at_locator",
                        ):
                            if metadata.get(key) != current_metadata.get(key):
                                metadata[key] = None
                    else:
                        artifact_metadata_by_id[artifact_id] = current_metadata
        return hashes
    except (OSError, TypeError, KeyError, ValueError):
        return {}


def _source_content_verification(
    node: dict,
    text: str,
    content_hash: str,
    source_element_indexes: list,
    artifact_sha256_by_id: dict[str, str] | None,
) -> dict | None:
    artifact_id = node.get("artifact_id")
    source_content_sha256 = node.get("source_content_sha256")
    source_locator = node.get("source_locator")
    version_content_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
    indexes = source_element_indexes
    artifact_sha256 = (artifact_sha256_by_id or {}).get(artifact_id)
    if (
        not isinstance(artifact_id, str)
        or not _sha256_value(artifact_sha256)
        or not _sha256_value(source_content_sha256)
        or not _sha256_value(content_hash)
        or content_hash != version_content_sha256
        or not isinstance(source_locator, str)
        or not source_locator.strip()
        or not isinstance(indexes, list)
        or not indexes
        or any(type(index) is not int or index < 0 for index in indexes)
    ):
        return None
    return {
        "status": "SOURCE_CONTENT_VERIFIED",
        "artifact_id": artifact_id,
        "artifact_sha256": artifact_sha256,
        "source_content_sha256": source_content_sha256,
        "version_content_sha256": version_content_sha256,
        "source_locator": source_locator,
        "source_element_indexes": indexes,
        "verification_basis": "VALIDATED_STRUCTURE_STAGE_BINDING",
    }


def _ordinary_metadata_blocked(version_id: str, coverage: dict | None) -> bool:
    """Chặn metadata tự động đúng version có Action tác động hoặc scope chưa rõ."""
    if not isinstance(coverage, dict):
        return False
    if coverage.get("coverage_status") == "CONFLICT":
        return True
    affected = coverage.get("affected_version_ids")
    if isinstance(affected, list) and all(isinstance(value, str) for value in affected):
        if version_id in affected:
            return True
    elif "affected_version_ids" in coverage or coverage.get("coverage_status") == "COMPLETE":
        return True

    candidates = coverage.get("unresolved_action_candidate_ids")
    if candidates is None:
        return coverage.get("coverage_reason_code") == "UNRESOLVED_ACTION_TARGETS"
    valid_candidates = isinstance(candidates, list) and all(
        isinstance(value, str) and value for value in candidates
    )
    if not isinstance(candidates, list):
        return True
    if not candidates:
        return coverage.get("coverage_reason_code") == "UNRESOLVED_ACTION_TARGETS"
    if not valid_candidates:
        return True
    scopes = coverage.get("unresolved_action_scopes")
    if (
        coverage.get("_unresolved_action_scopes_validated") is not True
        or not isinstance(scopes, list)
        or len(scopes) != len(candidates)
        or {item.get("action_candidate_id") for item in scopes if isinstance(item, dict)}
        != set(candidates)
    ):
        return True
    for scope in scopes:
        blocked = scope.get("blocked_version_ids") if isinstance(scope, dict) else None
        if not isinstance(blocked, list) or not all(isinstance(value, str) for value in blocked):
            return True
        if version_id in blocked:
            return True
    return False


def _write_version(
    files: dict,
    counts: Counter,
    effectivity_summary: dict,
    node: dict,
    provision_id: str,
    text: str,
    content_hash: str,
    version_kind: str,
    source_element_indexes: list,
    extra: dict | None = None,
    document: dict | None = None,
    snapshot_cutoff: str | None = None,
    action_coverage: dict[str, dict] | None = None,
    artifact_sha256_by_id: dict[str, str] | None = None,
    artifact_metadata_by_id: dict[str, dict] | None = None,
) -> None:
    """Ghi một phiên bản ứng viên kèm interval hiệu lực tương ứng."""
    version_id = _stable_id("provision-version", provision_id, content_hash)
    source_content_verification = _source_content_verification(
        node, text, content_hash, source_element_indexes, artifact_sha256_by_id
    )
    if source_content_verification is None:
        counts["source_content_verification:SOURCE_CONTENT_PROOF_ABSENT"] += 1
    else:
        counts["source_content_verification:SOURCE_CONTENT_VERIFIED"] += 1
    _write_line(
        files["provision_versions.jsonl"],
        {
            "version_id": version_id,
            "provision_id": provision_id,
            "text_raw": None,
            "text_normalized": text,
            "content_hash": content_hash,
            "language": "vi",
            "version_kind": version_kind,
            "artifact_id": node["artifact_id"],
            "artifact_locator": node["source_locator"],
            "source_element_indexes": source_element_indexes,
            "source_content_sha256": node["source_content_sha256"],
            "verification_status": "CANDIDATE_TRANSITION_UNRESOLVED",
        }
        | (
            {"source_content_verification": source_content_verification}
            if source_content_verification is not None
            else {}
        )
        | (extra or {}),
    )
    summary = effectivity_summary.get(node["document_id"])
    valid_from, start_state, basis, interval_status = _effectivity_bounds(summary)
    metadata = _metadata_effectivity(document, summary, snapshot_cutoff or "")
    interval = {
        "interval_id": _stable_id("effectivity-interval", version_id, 0),
        "version_id": version_id,
        "document_id": node["document_id"],
        "valid_from": valid_from,
        "valid_to": None,
        "start_bound_state": start_state,
        "end_bound_state": "UNKNOWN",
        "legal_basis_provision_id": basis,
        "verification_status": interval_status,
        "snapshot_eligibility": "UNKNOWN",
        "ordinary_metadata_blocked": _ordinary_metadata_blocked(
            version_id, (action_coverage or {}).get(node["document_id"])
        ),
    }
    if document and document.get("document_id") == node.get("document_id"):
        interval["source_role"] = _source_role(document)
        status_assertion = _official_status_assertion(
            document, node["document_id"], artifact_metadata_by_id
        )
        if status_assertion is not None:
            interval["official_status_assertion"] = status_assertion
    if metadata is not None:
        if valid_from is None or valid_from == metadata["valid_from"]:
            interval = interval | metadata
        elif (
            document
            and document.get("effectivity_status_raw") == "Hết hiệu lực toàn bộ"
            and metadata.get("end_bound_state") == "KNOWN"
        ):
            # Ngày bắt đầu từ Action vẫn giữ nguyên; chỉ lấy biên cuối metadata chính thức.
            interval = interval | {
                key: metadata[key]
                for key in (
                    "valid_to",
                    "end_bound_state",
                    "verification_status",
                    "end_bound_source",
                    "end_bound_assertion_id",
                    "end_bound_artifact_id",
                    "end_bound_artifact_locator",
                    "end_bound_status_assertion_id",
                    "end_bound_status_artifact_locator",
                )
                if key in metadata
            }
    partial_open = _partial_document_open_ended(
        document,
        {
            "version_id": version_id,
            "artifact_id": node["artifact_id"],
        },
        interval,
        (action_coverage or {}).get(node["document_id"]),
        snapshot_cutoff or "",
    )
    if partial_open is not None:
        interval = partial_open
        counts["effectivity_intervals:OPEN_ENDED_VERIFIED_PARTIAL_DOCUMENT_COVERAGE"] += 1
    _write_line(
        files["effectivity_intervals.jsonl"],
        interval,
    )
    counts["provision_versions"] += 1
    counts[f"effectivity_intervals:{interval['verification_status']}"] += 1


def _flush_composed(
    files: dict,
    counts: Counter,
    effectivity_summary: dict,
    entry: dict,
    documents: dict[str, dict] | None = None,
    snapshot_cutoff: str | None = None,
    action_coverage: dict[str, dict] | None = None,
    artifact_sha256_by_id: dict[str, str] | None = None,
    artifact_metadata_by_id: dict[str, dict] | None = None,
) -> None:
    """Ghi duy nhất một version gồm nội dung trực tiếp và hậu duệ của container."""
    if not entry["composable"]:
        return
    if not entry["parts"] or not entry["has_content"]:
        counts[f"provision_identities_without_version:{entry['node']['node_type']}"] += 1
        return
    parts = entry["parts"]
    heading = entry["node"].get("heading_text")
    if entry["node"]["node_type"] == "ARTICLE" and heading:
        parts = [heading, *parts]
    text = " ".join(parts)
    if len(text) > _MAX_COMPOSED_CHARACTERS:
        counts["provision_versions_composed_skipped_too_large"] += 1
        counts[f"provision_identities_without_version:{entry['node']['node_type']}"] += 1
        return
    _write_version(
        files,
        counts,
        effectivity_summary,
        entry["node"],
        entry["provision_id"],
        text,
        hashlib.sha256(text.encode()).hexdigest(),
        _COMPOSED_VERSION_KIND,
        sorted(set(entry["element_indexes"])),
        {
            "composed_from_provision_ids": entry["provision_ids"],
            "composed_descendant_count": len(entry["provision_ids"]),
        },
        documents.get(entry["node"]["document_id"]) if documents else None,
        snapshot_cutoff,
        action_coverage,
        artifact_sha256_by_id,
        artifact_metadata_by_id,
    )
    counts["provision_versions_composed"] += 1


def _write_structure_snapshot(
    files: dict,
    counts: Counter,
    effectivity_summary: dict,
    structure_path: Path,
    documents: dict[str, dict] | None = None,
    snapshot_cutoff: str | None = None,
    action_coverage: dict[str, dict] | None = None,
    artifact_sha256_by_id: dict[str, str] | None = None,
    artifact_metadata_by_id: dict[str, dict] | None = None,
) -> None:
    """Duyệt tiền thứ tự cây cấu trúc và ghi identity, phiên bản, interval.

    structure_candidates.jsonl được ghi theo tiền thứ tự trong từng văn bản, nên
    một ngăn xếp tổ tiên là đủ để tổng hợp nội dung con mà không phải nạp toàn bộ
    hai triệu node vào bộ nhớ.
    """
    open_path: list[dict] = []
    with structure_path.open(encoding="utf-8") as source:
        parents_with_children = {
            json.loads(line).get("parent_node_candidate_id") for line in source
        }
    seen: set[str] = set()
    with structure_path.open(encoding="utf-8") as source:
        for line in source:
            node = json.loads(line)
            node_id = node["node_candidate_id"]
            if node_id in seen:
                raise ReconstructionError(f"duplicate structure node: {node_id}")
            seen.add(node_id)
            provision_id = _provision_id(node["node_candidate_id"])
            parent_candidate_id = node.get("parent_node_candidate_id")
            parent_id = _provision_id(parent_candidate_id)
            while open_path and open_path[-1]["node_candidate_id"] != parent_candidate_id:
                _flush_composed(
                    files,
                    counts,
                    effectivity_summary,
                    open_path.pop(),
                    documents,
                    snapshot_cutoff,
                    action_coverage,
                    artifact_sha256_by_id,
                    artifact_metadata_by_id,
                )
            if parent_candidate_id is not None:
                if not open_path:
                    raise ReconstructionError(f"missing or unordered parent: {node_id}")
                parent = open_path[-1]["node"]
                if any(
                    node[key] != parent[key]
                    for key in ("document_id", "artifact_id", "source_content_sha256")
                ):
                    raise ReconstructionError(f"cross-source structure parent: {node_id}")
                if node["structure_path"][:-1] != parent["structure_path"]:
                    raise ReconstructionError(f"structure parent path mismatch: {node_id}")
                if node["node_order"] <= parent["node_order"]:
                    raise ReconstructionError(f"structure parent order mismatch: {node_id}")
                heading_indexes = node.get("source_element_indexes") or []
                for ancestor in open_path:
                    direct_indexes = ancestor["node"].get("direct_content_element_indexes") or []
                    if (
                        direct_indexes
                        and heading_indexes
                        and max(direct_indexes) >= min(heading_indexes)
                    ):
                        raise ReconstructionError(
                            f"interleaved source order requires reparse: {node_id}"
                        )
            _write_line(
                files["provision_identities.jsonl"],
                {
                    "provision_id": provision_id,
                    "document_id": node["document_id"],
                    "parent_id": parent_id,
                    "node_type": node["node_type"],
                    "label_raw": node.get("label_raw"),
                    "display_order": node["node_order"],
                    "path_raw": node["structure_path"],
                    "source_node_candidate_id": node["node_candidate_id"],
                    "identity_status": "CANDIDATE_SOURCE_STRUCTURE",
                },
            )
            counts["provision_identities"] += 1
            text = node.get("direct_content")
            composable = (
                node_id in parents_with_children and node["node_type"] in _COMPOSABLE_NODE_TYPES
            )
            heading_indexes = node.get("source_element_indexes", [])
            if text:
                if hashlib.sha256(text.encode()).hexdigest() != node.get("direct_content_sha256"):
                    raise ReconstructionError(f"structure content hash mismatch: {node_id}")
                labelled = _labelled_content(node)
                indexes = node["direct_content_element_indexes"]
                for ancestor in open_path:
                    if ancestor["composable"]:
                        ancestor["has_content"] = True
                        ancestor["parts"].append(labelled)
                        ancestor["provision_ids"].append(provision_id)
                        ancestor["element_indexes"].extend(indexes)
                if not composable:
                    _write_version(
                        files,
                        counts,
                        effectivity_summary,
                        node,
                        provision_id,
                        text,
                        node["direct_content_sha256"],
                        "SOURCE_SNAPSHOT_CANDIDATE",
                        indexes,
                        document=documents.get(node["document_id"]) if documents else None,
                        snapshot_cutoff=snapshot_cutoff,
                        action_coverage=action_coverage,
                        artifact_sha256_by_id=artifact_sha256_by_id,
                        artifact_metadata_by_id=artifact_metadata_by_id,
                    )
            else:
                counts["provision_identities_without_direct_content"] += 1
                if not composable:
                    counts[f"provision_identities_without_version:{node['node_type']}"] += 1
                if composable and node["node_type"] in {"CLAUSE", "POINT"}:
                    for ancestor in open_path:
                        if ancestor["composable"]:
                            ancestor["element_indexes"].extend(heading_indexes)
                            if node.get("label_raw"):
                                marker = f"{node['label_raw']}{'.' if node['node_type'] == 'CLAUSE' else ')'}"
                                ancestor["parts"].append(marker)
                                ancestor["provision_ids"].append(provision_id)
            open_path.append(
                {
                    "node_candidate_id": node["node_candidate_id"],
                    "node": node,
                    "provision_id": provision_id,
                    "composable": composable,
                    "has_content": bool(text),
                    "parts": [text] if text else [],
                    "provision_ids": [],
                    "element_indexes": list(heading_indexes)
                    + list(node.get("direct_content_element_indexes") or []),
                }
            )
    while open_path:
        _flush_composed(
            files,
            counts,
            effectivity_summary,
            open_path.pop(),
            documents,
            snapshot_cutoff,
            action_coverage,
            artifact_sha256_by_id,
            artifact_metadata_by_id,
        )


def reconstruct(
    catalog_path: str | Path,
    identity_dir: str | Path,
    structure_dir: str | Path,
    relations_dir: str | Path,
    legal_candidates_dir: str | Path,
    action_targets_dir: str | Path,
    adjudication_dir: str | Path,
    output_dir: str | Path,
    action_coverage_path: str | Path | None = None,
    *,
    review_resolution_path: str | Path | None = None,
) -> dict:
    """Tạo các bảng quy phạm chỉ chứa ứng viên; không biến biên chưa phân giải thành biên mở."""

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    input_gate = reconciliation_gate(
        catalog_path,
        identity_dir,
        structure_dir,
        relations_dir,
        legal_candidates_dir,
        action_targets_dir,
        output_dir / "input_gate.json",
        adjudication_dir,
    )
    catalog, catalog_sha256 = load_catalog(catalog_path)
    scope_config_sha256 = catalog["catalog_lineage"]["scope_config_sha256"]
    if catalog_sha256 != input_gate["catalog_sha256"]:
        raise ReconstructionError("input gate catalog hash differs from reconstruction catalog")
    resolution = (
        load_resolution(
            review_resolution_path,
            snapshot_cutoff=input_gate["snapshot_cutoff"],
            catalog_sha256=catalog_sha256,
        )
        if review_resolution_path is not None
        else None
    )
    documents = _identity_documents(Path(identity_dir))
    artifact_metadata_by_id = {}
    identity_artifact_ids = {
        document.get("artifact_id")
        for document in documents.values()
        if isinstance(document.get("artifact_id"), str)
    }
    artifact_sha256_by_id = _structure_artifact_hashes(
        Path(structure_dir),
        catalog,
        catalog_sha256,
        artifact_metadata_by_id,
        identity_artifact_ids,
    )
    adjudication_dir = Path(adjudication_dir)
    effectivity, actions, decision_count = _load_adjudicated_candidates(adjudication_dir)
    action_coverage, action_coverage_sha256 = _load_action_coverage(
        Path(action_coverage_path) if action_coverage_path is not None else None,
        input_gate["snapshot_cutoff"],
    )
    effectivity_summary = {
        document_id: _summarize_effectivity(bucket)
        | {"evidence": sorted(bucket["evidence"], key=lambda item: item["adjudication_id"])}
        for document_id, bucket in effectivity.items()
    }

    temporary_paths = {}
    files = {}
    counts = Counter()
    started_at = _utc_now()
    try:
        for name in _OUTPUTS:
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - một bộ đầu ra nguyên tử
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            files[name] = file
            temporary_paths[name] = Path(file.name)

        for document_id, summary in sorted(effectivity_summary.items()):
            _write_line(
                files["document_effectivity.jsonl"],
                {
                    "document_id": document_id,
                    **summary,
                    "verification_status": "CANDIDATE_RECONCILED",
                },
            )
            counts[f"document_effectivity:{summary['reconciliation_status']}"] += 1

        _write_structure_snapshot(
            files,
            counts,
            effectivity_summary,
            Path(structure_dir) / "structure_candidates.jsonl",
            documents,
            input_gate["snapshot_cutoff"],
            action_coverage,
            artifact_sha256_by_id,
            artifact_metadata_by_id,
        )

        for item, decision in actions:
            asserting_document_id = item["asserting_document"]["document_id"]
            summary = effectivity_summary.get(asserting_document_id)
            effective_date = (
                summary["verified_dates"][0]
                if summary and summary["reconciliation_status"] == "VERIFIED_UNIQUE_SOURCE_DATE"
                else None
            )
            metadata = _metadata_effectivity(
                documents.get(asserting_document_id),
                summary,
                input_gate["snapshot_cutoff"],
            )
            if effective_date is None and metadata is not None:
                effective_date = metadata["valid_from"]
            effective_date_state = "KNOWN" if effective_date else "UNKNOWN"
            for target in item["candidate_target_documents"]:
                action_id = _stable_id(
                    "legislative-action", item["subject_id"], target["document_id"]
                )
                _write_line(
                    files["legislative_actions.jsonl"],
                    {
                        "action_id": action_id,
                        "source_action_candidate_id": item["subject_id"],
                        "source_adjudication_id": decision["adjudication_id"],
                        "action_type": item["action_type"],
                        "asserted_by_provision_id": _provision_id(
                            item["asserting_node_candidate_id"]
                        ),
                        "target_entity_type": "DOCUMENT",
                        "target_entity_id": target["document_id"],
                        "affected_span": item.get("target_references_raw"),
                        "event_date": None,
                        "effective_date": effective_date,
                        "effective_date_bound_state": effective_date_state,
                        "effective_date_source": (
                            "ADJUDICATED_EFFECTIVITY_CANDIDATE"
                            if summary
                            and summary["reconciliation_status"] == "VERIFIED_UNIQUE_SOURCE_DATE"
                            else "VBPL_OFFICIAL_EFFECTIVE_FROM_ASSERTION"
                            if metadata is not None
                            else None
                        ),
                        "effective_date_assertion_id": (
                            metadata.get("start_bound_assertion_id") if metadata else None
                        ),
                        "effective_date_artifact_id": (
                            metadata.get("start_bound_artifact_id") if metadata else None
                        ),
                        "effective_date_artifact_locator": (
                            metadata.get("start_bound_artifact_locator") if metadata else None
                        ),
                        "creates_version_id": None,
                        "ends_version_id": None,
                        "artifact_id": decision["review_evidence"]["artifact_id"],
                        "artifact_locator": decision["review_evidence"]["artifact_locator"],
                        "source_span_start": decision["review_evidence"]["source_span_start"],
                        "source_span_end": decision["review_evidence"]["source_span_end"],
                        "verification_status": "EVIDENCE_VERIFIED_TRANSITION_UNRESOLVED",
                        "normative_graph_eligible": False,
                    },
                )
                counts["legislative_actions"] += 1
                counts[f"legislative_actions_effective_date:{effective_date_state}"] += 1

        with (Path(relations_dir) / "document_relation_candidates.jsonl").open(
            encoding="utf-8"
        ) as source:
            for line in source:
                candidate = json.loads(line)
                target_document_id = candidate.get("target_document_id")
                _write_line(
                    files["relations.jsonl"],
                    {
                        "relation_id": _stable_id("relation", candidate["relation_candidate_id"]),
                        "source_relation_candidate_id": candidate["relation_candidate_id"],
                        "source_entity_type": "DOCUMENT",
                        "source_entity_id": candidate["source_document_id"],
                        "target_entity_type": (
                            "DOCUMENT" if target_document_id else "UNRESOLVED_EXTERNAL_ALIAS"
                        ),
                        "target_entity_id": target_document_id
                        or candidate.get("target_external_id"),
                        "relation_type": f"VBPL_REFERENCE_TYPE_{candidate['relation_type_raw']}",
                        "legal_basis_provision_id": None,
                        "valid_from": None,
                        "valid_to": None,
                        "start_bound_state": "UNKNOWN",
                        "end_bound_state": "UNKNOWN",
                        "artifact_id": candidate.get("artifact_id"),
                        "artifact_locator": candidate.get("artifact_locator"),
                        "verification_status": "CANDIDATE",
                        "normative_graph_eligible": False,
                    },
                )
                counts["relations"] += 1

        for file in files.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
        if resolution is not None:
            interval_path = output_dir / "effectivity_intervals.jsonl"
            rows = [
                json.loads(line)
                for line in interval_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            try:
                apply_owned_resolutions(
                    rows,
                    resolution,
                    "reconstruction",
                    case_fields={"RECONSTRUCTION_END_BOUND": ("version_id",)},
                    positive_predicates={
                        "RECONSTRUCTION_END_BOUND": lambda row: (
                            row.get("end_bound_state") == "KNOWN"
                            and isinstance(row.get("valid_to"), str)
                            and bool(row["valid_to"])
                        )
                    },
                )
            except ReviewResolutionError as error:
                raise ReconstructionError(str(error)) from error
            interval_path.write_text(
                "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
                encoding="utf-8",
            )
    finally:
        actions.close()
        for file in files.values():
            if not file.closed:
                file.close()
        for temporary_path in temporary_paths.values():
            temporary_path.unlink(missing_ok=True)

    output_sha256 = {name: _sha256(output_dir / name) for name in _OUTPUTS}
    run = {
        "schema_version": 1,
        "reconstruction_run_id": str(uuid.uuid4()),
        "snapshot_cutoff": input_gate["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": scope_config_sha256,
        "input_gate_run_id": input_gate["reconciliation_gate_run_id"],
        "inputs": {
            **input_gate["output_sha256"],
            **(
                {
                    "review_resolution": {
                        "path": resolution.path.as_posix(),
                        "sha256": resolution.sha256,
                    }
                }
                if resolution is not None
                else {}
            ),
        },
        "status": "SUCCEEDED",
        "normative_snapshot_status": "NOT_READY",
        "verified_normative_versions": 0,
        "verified_effectivity_intervals": 0,
        "verified_graph_edges": 0,
        "counts": dict(sorted(counts.items())),
        "adjudication_subjects": decision_count,
        "blockers": [
            "PROVISION_TRANSITIONS_UNRESOLVED",
            "EFFECTIVITY_END_BOUNDS_UNKNOWN",
            "RELATIONS_UNADJUDICATED",
        ],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "output_sha256": output_sha256,
    }
    if action_coverage_sha256 is not None:
        run["inputs"] = dict(run["inputs"])
        run["inputs"]["action_coverage.jsonl"] = action_coverage_sha256
    run_path = output_dir / "run.json"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        json.dump(run, file, ensure_ascii=False, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())
        temporary_run = Path(file.name)
    temporary_run.replace(run_path)
    return run


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog")
    parser.add_argument("identity_dir")
    parser.add_argument("structure_dir")
    parser.add_argument("relations_dir")
    parser.add_argument("legal_candidates_dir")
    parser.add_argument("action_targets_dir")
    parser.add_argument("adjudication_dir")
    parser.add_argument("output_dir")
    parser.add_argument("--action-coverage", dest="action_coverage_path")
    parser.add_argument("--review-resolution")
    args = parser.parse_args(argv)
    try:
        result = reconstruct(
            args.catalog,
            args.identity_dir,
            args.structure_dir,
            args.relations_dir,
            args.legal_candidates_dir,
            args.action_targets_dir,
            args.adjudication_dir,
            args.output_dir,
            args.action_coverage_path,
            review_resolution_path=args.review_resolution,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
