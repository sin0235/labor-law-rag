"""Sinh chứng chỉ coverage cho văn bản hết hiệu lực một phần."""

from __future__ import annotations

import argparse
import json
import tempfile
import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line


class ActionCoverageError(ValueError):
    """Không thể sinh chứng chỉ coverage từ các Action đã phân giải."""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ActionCoverageError(f"JSONL không hợp lệ tại {path}:{line_number}") from error
            if not isinstance(row, dict):
                raise ActionCoverageError(f"Dòng không phải object tại {path}:{line_number}")
            rows.append(row)
    return rows


def _load_config(path: Path, snapshot_cutoff: str) -> tuple[set[str], dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("snapshot_cutoff") != snapshot_cutoff:
        raise ActionCoverageError("config action coverage khác snapshot")
    numbers = data.get("target_document_numbers")
    if not isinstance(numbers, list) or not all(isinstance(item, str) for item in numbers):
        raise ActionCoverageError("target_document_numbers không hợp lệ")
    excluded = data.get("excluded_action_candidate_ids", {})
    if not isinstance(excluded, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in excluded.items()
    ):
        raise ActionCoverageError("excluded_action_candidate_ids không hợp lệ")
    return set(numbers), excluded


def _documents(identity_dir: Path, numbers: set[str]) -> tuple[dict[str, dict], dict[str, dict]]:
    """Chọn văn bản partial và ghi nhận target không thuộc tập partial hiện hành."""
    canonical_by_number: dict[str, list[dict]] = defaultdict(list)
    for row in _load_jsonl(identity_dir / "documents.jsonl"):
        number = row.get("number_normalized")
        if number in numbers and row.get("is_canonical") is True:
            canonical_by_number[number].append(row)

    selected = {}
    coverage_gaps = {}
    for number in sorted(numbers):
        candidates = canonical_by_number.get(number, [])
        partial = [
            row
            for row in candidates
            if row.get("effectivity_status_raw") == "Hết hiệu lực một phần"
        ]
        if partial:
            selected.update({row["document_id"]: row for row in partial})
            continue
        if not candidates:
            coverage_gaps[number] = {
                "reason_code": "NO_CANONICAL_DOCUMENT_IN_SNAPSHOT",
                "document_ids": [],
                "observed_statuses": [],
            }
            continue
        coverage_gaps[number] = {
            "reason_code": "NON_PARTIAL_CANONICAL",
            "document_ids": sorted(
                row["document_id"] for row in candidates if isinstance(row.get("document_id"), str)
            ),
            "observed_statuses": sorted(
                {row.get("effectivity_status_raw") or "UNKNOWN" for row in candidates}
            ),
        }
    return selected, coverage_gaps


def _version_ids_by_provision(reconstruction_dir: Path) -> dict[str, list[str]]:
    result = defaultdict(list)
    for row in _load_jsonl(reconstruction_dir / "provision_versions.jsonl"):
        provision_id = row.get("provision_id")
        version_id = row.get("version_id")
        if isinstance(provision_id, str) and isinstance(version_id, str):
            result[provision_id].append(version_id)
    return {key: sorted(value) for key, value in result.items()}


def _version_ids_by_scope(
    reconstruction_dir: Path,
) -> dict[tuple[str, tuple[str, ...]], list[str]]:
    identity_path = reconstruction_dir / "provision_identities.jsonl"
    if not identity_path.exists():
        return {}
    paths = {}
    for row in _load_jsonl(identity_path):
        provision_id = row.get("provision_id")
        path_raw = row.get("path_raw")
        if (
            isinstance(provision_id, str)
            and isinstance(path_raw, list)
            and all(isinstance(part, str) for part in path_raw)
        ):
            document_id = row.get("document_id")
            if isinstance(document_id, str):
                paths[provision_id] = (document_id, tuple(path_raw))
    result = defaultdict(list)
    for row in _load_jsonl(reconstruction_dir / "provision_versions.jsonl"):
        version_id = row.get("version_id")
        document_path = paths.get(row.get("provision_id"))
        if not isinstance(version_id, str) or document_path is None:
            continue
        document_id, path = document_path
        for end in range(1, len(path) + 1):
            result[(document_id, path[:end])].append(version_id)
    return {key: sorted(value) for key, value in result.items()}


def _provision_scopes(reconstruction_dir: Path) -> dict[str, tuple[str, tuple[str, ...]]]:
    identity_path = reconstruction_dir / "provision_identities.jsonl"
    if not identity_path.exists():
        return {}
    result = {}
    for row in _load_jsonl(identity_path):
        provision_id = row.get("provision_id")
        document_id = row.get("document_id")
        path_raw = row.get("path_raw")
        if (
            isinstance(provision_id, str)
            and isinstance(document_id, str)
            and isinstance(path_raw, list)
            and all(isinstance(part, str) for part in path_raw)
        ):
            result[provision_id] = (document_id, tuple(path_raw))
    return result


def _covered_row(row: dict) -> bool:
    action_type = row.get("action_type")
    status = row.get("resolution_status")
    if action_type == "ADD":
        return (
            status in {"EXACT_ANCHOR_MATCH", "EXACT_UNIQUE"}
            and row.get("addition_anchor_status") == "EXACT_ANCHOR_MATCH"
        )
    if action_type in {"AMEND", "REPEAL", "REPLACE"}:
        return status == "EXACT_UNIQUE"
    return False


def build_action_coverage(
    identity_dir: str | Path,
    reconstruction_dir: str | Path,
    provision_targets_dir: str | Path,
    output_path: str | Path,
    config_path: str | Path,
    snapshot_cutoff: str,
) -> dict:
    """Sinh certificate từ target Action đã giải quyết, giữ explicit exclusion có lý do."""

    started_at = _utc_now()
    identity_dir = Path(identity_dir)
    reconstruction_dir = Path(reconstruction_dir)
    provision_targets_dir = Path(provision_targets_dir)
    output_path = Path(output_path)
    config_path = Path(config_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    numbers, excluded = _load_config(config_path, snapshot_cutoff)
    documents, coverage_gaps = _documents(identity_dir, numbers)
    versions_by_provision = _version_ids_by_provision(reconstruction_dir)
    versions_by_scope = _version_ids_by_scope(reconstruction_dir)
    provision_scopes = _provision_scopes(reconstruction_dir)
    rows_by_document: dict[str, list[dict]] = {document_id: [] for document_id in documents}
    for row in _load_jsonl(provision_targets_dir / "action_provision_targets.jsonl"):
        document_id = row.get("target_document_id")
        if document_id in rows_by_document:
            rows_by_document[document_id].append(row)

    counts = Counter(
        action_coverage_documents=len(documents),
        coverage_gaps=len(coverage_gaps),
    )
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=output_path.parent, delete=False
    ) as file:
        temporary_path = Path(file.name)
        try:
            for document_id in sorted(documents):
                document = documents[document_id]
                evidence = []
                affected_version_ids = set()
                verified_action_ids = set()
                unresolved_action_candidate_ids = []
                coverage_scope_paths = set()
                source_artifact_ids = {document["artifact_id"]}
                excluded_for_document = {}
                for row in rows_by_document[document_id]:
                    action_id = row.get("source_action_candidate_id")
                    if action_id in excluded:
                        excluded_for_document[action_id] = excluded[action_id]
                        continue
                    if not _covered_row(row):
                        if isinstance(action_id, str):
                            unresolved_action_candidate_ids.append(action_id)
                        continue
                    if isinstance(action_id, str):
                        verified_action_ids.add(action_id)
                    if isinstance(row.get("artifact_id"), str):
                        source_artifact_ids.add(row["artifact_id"])
                    for key in row.get("complete_scope_keys") or []:
                        if isinstance(key, list) and all(isinstance(part, str) for part in key):
                            coverage_scope_paths.add(tuple(key))
                    if row.get("action_type") != "ADD":
                        scoped_versions = {
                            version_id
                            for provision_id in row.get("candidate_provision_ids") or []
                            for version_id in versions_by_scope.get(
                                provision_scopes.get(provision_id, (None, ())), []
                            )
                        }
                        if scoped_versions:
                            affected_version_ids.update(scoped_versions)
                        else:
                            for provision_id in row.get("candidate_provision_ids") or []:
                                affected_version_ids.update(
                                    versions_by_provision.get(provision_id, [])
                                )
                    evidence.append(
                        {
                            "action_id": action_id,
                            "action_type": row.get("action_type"),
                            "artifact_id": row.get("artifact_id"),
                            "artifact_locator": row.get("artifact_locator"),
                            "candidate_provision_ids": row.get("candidate_provision_ids") or [],
                            "resolution_status": row.get("resolution_status"),
                            "source_span_start": row.get("source_span_start"),
                            "source_span_end": row.get("source_span_end"),
                            "target_references": row.get("target_references_raw") or [],
                        }
                    )
                status = "COMPLETE" if not unresolved_action_candidate_ids else "INCOMPLETE"
                counts[f"coverage_status:{status}"] += 1
                counts["verified_actions"] += len(verified_action_ids)
                counts["affected_version_ids"] += len(affected_version_ids)
                _write_line(
                    file,
                    {
                        "document_id": document_id,
                        "document_number": document["number_normalized"],
                        "snapshot_cutoff": snapshot_cutoff,
                        "coverage_status": status,
                        "coverage_basis": "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT",
                        "coverage_certificate_id": _stable_id(
                            "coverage",
                            document_id,
                            snapshot_cutoff,
                            _sha256(config_path),
                            _sha256(provision_targets_dir / "action_provision_targets.jsonl"),
                        ),
                        "coverage_notes": "Chỉ khóa provision version là target trực tiếp của Action sửa đổi/bãi bỏ/thay thế đã phân giải; ADD chỉ xác minh coverage và không đóng version cũ.",
                        "coverage_scope_paths": [list(key) for key in sorted(coverage_scope_paths)],
                        "source_artifact_ids": sorted(source_artifact_ids),
                        "verified_action_ids": sorted(verified_action_ids),
                        "excluded_action_candidate_ids": excluded_for_document,
                        "unresolved_action_candidate_ids": sorted(unresolved_action_candidate_ids),
                        "affected_version_ids": sorted(affected_version_ids),
                        "coverage_evidence": evidence,
                    },
                )
        except Exception:
            temporary_path.unlink(missing_ok=True)
            raise
    temporary_path.replace(output_path)

    run = {
        "schema_version": 1,
        "action_coverage_run_id": str(uuid.uuid4()),
        "status": "SUCCEEDED",
        "snapshot_cutoff": snapshot_cutoff,
        "started_at": started_at,
        "ended_at": _utc_now(),
        "inputs": {
            "config": _sha256(config_path),
            "identity_documents": _sha256(identity_dir / "documents.jsonl"),
            "reconstruction_provision_versions": _sha256(
                reconstruction_dir / "provision_versions.jsonl"
            ),
            "provision_targets": _sha256(provision_targets_dir / "action_provision_targets.jsonl"),
        },
        "output_sha256": {"action_coverage.jsonl": _sha256(output_path)},
        "counts": dict(counts),
        "coverage_gaps": coverage_gaps,
    }
    (output_path.parent / "action_coverage_run.json").write_text(
        json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return run


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("identity_dir")
    parser.add_argument("reconstruction_dir")
    parser.add_argument("provision_targets_dir")
    parser.add_argument("output_path")
    parser.add_argument("--config", required=True)
    parser.add_argument("--snapshot-cutoff", default="2026-09-04")
    args = parser.parse_args()
    result = build_action_coverage(
        args.identity_dir,
        args.reconstruction_dir,
        args.provision_targets_dir,
        args.output_path,
        args.config,
        args.snapshot_cutoff,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
