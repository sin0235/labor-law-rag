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


def _version_ids_by_provision(
    reconstruction_dir: Path, version_rows: list[dict] | None = None
) -> dict[str, list[str]]:
    result = defaultdict(list)
    rows = (
        version_rows
        if version_rows is not None
        else _load_jsonl(reconstruction_dir / "provision_versions.jsonl")
    )
    for row in rows:
        provision_id = row.get("provision_id")
        version_id = row.get("version_id")
        if isinstance(provision_id, str) and isinstance(version_id, str):
            result[provision_id].append(version_id)
    return {key: sorted(value) for key, value in result.items()}


def _version_ids_by_scope(
    reconstruction_dir: Path,
    version_rows: list[dict] | None = None,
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
    rows = (
        version_rows
        if version_rows is not None
        else _load_jsonl(reconstruction_dir / "provision_versions.jsonl")
    )
    for row in rows:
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


def _impacted_version_ids(
    document_id: str,
    provision_ids: list[str],
    provision_scopes: dict[str, tuple[str, tuple[str, ...]]],
    versions_by_scope: dict[tuple[str, tuple[str, ...]], list[str]],
    version_rows: list[dict],
) -> set[str] | None:
    """Lấy version trong scope cùng composed version có binding hậu duệ đã ghi."""
    target_paths = []
    for provision_id in provision_ids:
        scope = provision_scopes.get(provision_id)
        if scope is None or scope[0] != document_id:
            return None
        target_paths.append(scope[1])

    scoped_provision_ids = {
        provision_id
        for provision_id, (scope_document, path) in provision_scopes.items()
        if scope_document == document_id
        and any(path[: len(target)] == target for target in target_paths)
    }
    impacted = {
        version_id
        for path in target_paths
        for version_id in versions_by_scope.get((document_id, path), [])
    }
    for row in version_rows:
        version_id = row.get("version_id")
        composed_ids = row.get("composed_from_provision_ids")
        if (
            isinstance(version_id, str)
            and row.get("version_kind") == "SOURCE_COMPOSED_FROM_DESCENDANTS_CANDIDATE"
            and isinstance(composed_ids, list)
            and scoped_provision_ids.intersection(composed_ids)
        ):
            impacted.add(version_id)
    return impacted


def _unresolved_scope(
    row: dict,
    document_id: str,
    provision_scopes: dict[str, tuple[str, tuple[str, ...]]],
    versions_by_scope: dict[tuple[str, tuple[str, ...]], list[str]],
    version_rows: list[dict],
) -> dict | None:
    """Chỉ khu biệt candidate khi mọi target reference có đường dẫn đầy đủ."""
    references = row.get("parsed_references")
    raw_references = row.get("target_references_raw")
    scope_keys = row.get("complete_scope_keys")
    if (
        row.get("reference_scope_complete") is not True
        or not isinstance(references, list)
        or not references
        or not isinstance(raw_references, list)
        or not raw_references
        or not all(isinstance(value, str) and value for value in raw_references)
        or not isinstance(scope_keys, list)
        or not scope_keys
        or not all(
            isinstance(key, list) and key and all(isinstance(part, str) for part in key)
            for key in scope_keys
        )
    ):
        return None

    parsed_keys = set()
    provision_ids = set()
    parsed_raw_references = set()
    normalized_references = []
    for reference in references:
        key = reference.get("structure_key") if isinstance(reference, dict) else None
        candidates = (
            reference.get("candidate_provision_ids") if isinstance(reference, dict) else None
        )
        raw = reference.get("reference_raw") if isinstance(reference, dict) else None
        if (
            not isinstance(key, list)
            or not key
            or not all(isinstance(part, str) for part in key)
            or not isinstance(candidates, list)
            or not candidates
            or not all(isinstance(item, str) and item for item in candidates)
            or not isinstance(raw, str)
            or not raw
        ):
            return None
        parsed_key = tuple(key)
        parsed_keys.add(parsed_key)
        parsed_raw_references.add(raw)
        for provision_id in candidates:
            scope = provision_scopes.get(provision_id)
            if (
                scope is None
                or scope[0] != document_id
                or scope[1][-len(parsed_key) :] != parsed_key
            ):
                return None
            provision_ids.add(provision_id)
        normalized_references.append(
            {
                "reference_raw": raw,
                "structure_key": key,
                "candidate_provision_ids": sorted(set(candidates)),
            }
        )

    expected_keys = {tuple(key) for key in scope_keys}
    if (
        parsed_keys != expected_keys
        or parsed_raw_references != set(raw_references)
        or provision_ids != set(row.get("candidate_provision_ids") or [])
    ):
        return None
    blocked = _impacted_version_ids(
        document_id,
        sorted(provision_ids),
        provision_scopes,
        versions_by_scope,
        version_rows,
    )
    if blocked is None:
        return None
    return {
        "action_candidate_id": row.get("source_action_candidate_id"),
        "candidate_provision_ids": sorted(provision_ids),
        "complete_scope_keys": [list(key) for key in sorted(expected_keys)],
        "target_references_raw": sorted(set(raw_references)),
        "parsed_references": sorted(
            normalized_references,
            key=lambda item: (item["reference_raw"], item["structure_key"]),
        ),
        "blocked_version_ids": sorted(blocked),
    }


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
    version_rows = _load_jsonl(reconstruction_dir / "provision_versions.jsonl")
    provision_versions_path = reconstruction_dir / "provision_versions.jsonl"
    provision_identities_path = reconstruction_dir / "provision_identities.jsonl"
    provision_targets_path = provision_targets_dir / "action_provision_targets.jsonl"
    versions_by_provision = _version_ids_by_provision(reconstruction_dir, version_rows)
    versions_by_scope = _version_ids_by_scope(reconstruction_dir, version_rows)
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
                unresolved_action_scopes = {}
                has_unlocalized_unresolved = False
                has_unlocalized_verified = False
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
                            scope = _unresolved_scope(
                                row,
                                document_id,
                                provision_scopes,
                                versions_by_scope,
                                version_rows,
                            )
                            if scope is None or action_id in unresolved_action_scopes:
                                has_unlocalized_unresolved = True
                            else:
                                unresolved_action_scopes[action_id] = scope
                        else:
                            has_unlocalized_unresolved = True
                        continue
                    if isinstance(action_id, str):
                        verified_action_ids.add(action_id)
                    else:
                        has_unlocalized_verified = True
                    if isinstance(row.get("artifact_id"), str):
                        source_artifact_ids.add(row["artifact_id"])
                    for key in row.get("complete_scope_keys") or []:
                        if isinstance(key, list) and all(isinstance(part, str) for part in key):
                            coverage_scope_paths.add(tuple(key))
                    if row.get("action_type") != "ADD":
                        candidate_ids = row.get("candidate_provision_ids")
                        scoped_versions = (
                            _impacted_version_ids(
                                document_id,
                                candidate_ids,
                                provision_scopes,
                                versions_by_scope,
                                version_rows,
                            )
                            if isinstance(candidate_ids, list)
                            and all(isinstance(value, str) for value in candidate_ids)
                            and candidate_ids
                            else None
                        )
                        if scoped_versions is None:
                            exact_versions = {
                                version_id
                                for provision_id in candidate_ids or []
                                for version_id in versions_by_provision.get(provision_id, [])
                            }
                            if provision_scopes or not exact_versions:
                                has_unlocalized_verified = True
                            for provision_id in candidate_ids or []:
                                affected_version_ids.update(
                                    versions_by_provision.get(provision_id, [])
                                )
                            affected_version_ids.update(exact_versions)
                        else:
                            affected_version_ids.update(scoped_versions)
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
                status = (
                    "COMPLETE"
                    if verified_action_ids
                    and affected_version_ids
                    and not has_unlocalized_verified
                    and not has_unlocalized_unresolved
                    and len(unresolved_action_scopes) == len(set(unresolved_action_candidate_ids))
                    else "INCOMPLETE"
                )
                reason_code = (
                    "UNRESOLVED_ACTION_TARGETS"
                    if status != "COMPLETE"
                    and (
                        unresolved_action_candidate_ids
                        or has_unlocalized_unresolved
                        or has_unlocalized_verified
                    )
                    else "NO_VERIFIED_ACTION_COVERAGE"
                    if status != "COMPLETE" and not verified_action_ids
                    else "NO_AFFECTED_VERSION_COVERAGE"
                    if status != "COMPLETE" and not affected_version_ids
                    else None
                )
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
                        "coverage_reason_code": reason_code,
                        "coverage_basis": "OFFICIAL_ACTION_COVERAGE_THROUGH_SNAPSHOT",
                        "coverage_certificate_id": _stable_id(
                            "coverage",
                            document_id,
                            snapshot_cutoff,
                            _sha256(config_path),
                            _sha256(provision_targets_dir / "action_provision_targets.jsonl"),
                        ),
                        "coverage_notes": "Khóa version trong scope provision đích và composed version chứa hậu duệ bị tác động; ADD chỉ xác minh coverage, không đóng version cũ.",
                        "coverage_scope_paths": [list(key) for key in sorted(coverage_scope_paths)],
                        "source_artifact_ids": sorted(source_artifact_ids),
                        "verified_action_ids": sorted(verified_action_ids),
                        "excluded_action_candidate_ids": excluded_for_document,
                        "unresolved_action_candidate_ids": sorted(
                            set(unresolved_action_candidate_ids)
                        ),
                        "unresolved_action_scopes": [
                            unresolved_action_scopes[action_id]
                            for action_id in sorted(unresolved_action_scopes)
                        ],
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
            **(
                {"reconstruction_provision_identities": _sha256(provision_identities_path)}
                if provision_identities_path.exists()
                else {}
            ),
            "reconstruction_provision_versions": _sha256(provision_versions_path),
            "provision_targets": _sha256(provision_targets_path),
        },
        "scope_source_records": {
            "provision_identities": {
                "path": provision_identities_path.resolve().as_posix(),
                "sha256": _sha256(provision_identities_path),
            }
            if provision_identities_path.exists()
            else None,
            "provision_versions": {
                "path": provision_versions_path.resolve().as_posix(),
                "sha256": _sha256(provision_versions_path),
            },
            "provision_targets": {
                "path": provision_targets_path.resolve().as_posix(),
                "sha256": _sha256(provision_targets_path),
            },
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
