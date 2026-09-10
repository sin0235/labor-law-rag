"""Phân giải tham chiếu siêu dữ liệu VBPL thành ứng viên quan hệ văn bản theo hướng thận trọng."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line


class RelationCandidateError(ValueError):
    """Đầu vào khẳng định hoặc định danh chưa phải đầu ra đã xác minh khớp danh mục."""


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _normalized_number(number: object) -> str:
    if not isinstance(number, str):
        return ""
    return re.sub(r"\s+", "", number).casefold()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _run(path: Path, label: str) -> dict:
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RelationCandidateError(f"invalid {label} run: {path}") from error
    if not isinstance(run, dict):
        raise RelationCandidateError(f"invalid {label} run: {path}")
    return run


def _verified_file(run: dict, path: Path, name: str, catalog_sha256: str, label: str) -> None:
    expected_sha256 = run.get("output_sha256", {}).get(name)
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not path.is_file()
        or _sha256(path) != expected_sha256
    ):
        raise RelationCandidateError(f"{label} is not a verified catalog-matching output")


def _alias_map(path: Path) -> dict[str, dict]:
    aliases: dict[str, dict] = {}
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                alias = json.loads(line)
            except json.JSONDecodeError as error:
                raise RelationCandidateError(
                    f"invalid alias JSON at {path}:{line_number}"
                ) from error
            if (
                not isinstance(alias, dict)
                or alias.get("source") != "vbpl"
                or not isinstance(alias.get("external_id"), str)
                or not isinstance(alias.get("entity_id"), str)
            ):
                raise RelationCandidateError(f"invalid VBPL alias at {path}:{line_number}")
            previous = aliases.get(alias["external_id"])
            if previous and previous["entity_id"] != alias["entity_id"]:
                raise RelationCandidateError(f"conflicting VBPL alias: {alias['external_id']}")
            aliases[alias["external_id"]] = alias
    return aliases


def _external_id(subject: object) -> str | None:
    if not isinstance(subject, str) or not subject.startswith("vbpl:"):
        return None
    return subject.removeprefix("vbpl:")


def _load_endpoint_aliases(
    path: str | Path | None,
    catalog_snapshot_cutoff: str,
    catalog_sha256: str,
    aliases: dict[str, dict],
) -> tuple[dict[str, dict], str | None]:
    """Tải và xác thực cấu hình alias điểm cuối theo cơ chế fail-closed."""
    if path is None:
        return {}, None
    alias_path = Path(path)
    try:
        content = alias_path.read_text(encoding="utf-8")
        data = json.loads(content)
    except (OSError, json.JSONDecodeError) as error:
        raise RelationCandidateError(f"invalid endpoint aliases JSON at {alias_path}") from error

    if not isinstance(data, dict):
        raise RelationCandidateError(f"invalid endpoint aliases JSON at {alias_path}")
    if data.get("schema_version") != 1:
        raise RelationCandidateError(
            f"unsupported endpoint aliases schema_version: {data.get('schema_version')}"
        )
    if data.get("snapshot_cutoff") != catalog_snapshot_cutoff:
        raise RelationCandidateError(
            f"endpoint aliases snapshot_cutoff mismatch: {data.get('snapshot_cutoff')}"
        )
    if data.get("catalog_sha256") != catalog_sha256:
        raise RelationCandidateError("endpoint aliases catalog_sha256 mismatch")
    queue_sha = data.get("source_endpoint_queue_sha256")
    if not isinstance(queue_sha, str) or not _SHA256_RE.fullmatch(queue_sha):
        raise RelationCandidateError(
            "invalid source_endpoint_queue_sha256 in endpoint aliases config"
        )

    raw_aliases = data.get("aliases")
    if not isinstance(raw_aliases, list):
        raise RelationCandidateError("endpoint aliases config aliases must be a list")
    queue_name = data.get("source_endpoint_queue_path")
    if not isinstance(queue_name, str) or not queue_name.strip():
        raise RelationCandidateError("source_endpoint_queue_path is required")
    queue_path = Path(queue_name)
    if not queue_path.is_absolute():
        queue_path = alias_path.parent / queue_path
    if not queue_path.is_file() or _sha256(queue_path) != queue_sha:
        raise RelationCandidateError("source_endpoint_queue_sha256 mismatch")

    alias_map: dict[str, dict] = {}
    for idx, item in enumerate(raw_aliases):
        if not isinstance(item, dict):
            raise RelationCandidateError(f"invalid alias row at index {idx}")
        legacy_id = item.get("legacy_external_id")
        canonical_id = item.get("canonical_external_id")
        expected_number = item.get("expected_document_number")
        if (
            not isinstance(legacy_id, str)
            or not legacy_id
            or not isinstance(canonical_id, str)
            or not canonical_id
            or not isinstance(expected_number, str)
            or not expected_number
        ):
            raise RelationCandidateError(f"invalid alias row at index {idx}")
        if legacy_id in alias_map:
            raise RelationCandidateError(f"duplicate legacy_external_id: {legacy_id}")
        if canonical_id not in aliases:
            raise RelationCandidateError(
                f"canonical ID không tồn tại trong external_aliases.jsonl: {canonical_id}"
            )
        alias_map[legacy_id] = item

    for item in alias_map.values():
        canonical = aliases[item["canonical_external_id"]]
        if not _normalized_number(canonical.get("external_label")) or _normalized_number(
            canonical.get("external_label")
        ) != _normalized_number(item["expected_document_number"]):
            raise RelationCandidateError("expected_document_number differs from canonical alias")
        for field in ("official_source_url", "resolution_basis", "reviewer", "reviewed_at"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise RelationCandidateError(f"endpoint alias provenance is missing: {field}")
        try:
            reviewed_at = datetime.fromisoformat(item["reviewed_at"])
        except ValueError as error:
            raise RelationCandidateError("invalid endpoint alias reviewed_at") from error
        if reviewed_at.tzinfo is None:
            raise RelationCandidateError("endpoint alias reviewed_at requires timezone")

    config_sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return alias_map, config_sha256


def build_relation_candidates(
    catalog_path: str | Path,
    extraction_dir: str | Path,
    identity_dir: str | Path,
    output_dir: str | Path,
    endpoint_aliases_path: str | Path | None = None,
) -> dict:
    """Chỉ phân giải điểm cuối; loại quan hệ thô vẫn là khẳng định hoặc ứng viên từ nguồn."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    extraction_dir = Path(extraction_dir)
    identity_dir = Path(identity_dir)
    assertions_path = extraction_dir / "relation_assertions.jsonl"
    extraction_run = _run(extraction_dir / "run.json", "extraction")
    _verified_file(
        extraction_run,
        assertions_path,
        "relation_assertions.jsonl",
        catalog_sha256,
        "relation assertions",
    )
    aliases_path = identity_dir / "external_aliases.jsonl"
    identity_run = _run(identity_dir / "run.json", "identity")
    _verified_file(
        identity_run,
        aliases_path,
        "external_aliases.jsonl",
        catalog_sha256,
        "external aliases",
    )
    aliases = _alias_map(aliases_path)
    _verified_file(
        extraction_run,
        extraction_dir / "documents.jsonl",
        "documents.jsonl",
        catalog_sha256,
        "extraction documents",
    )
    if (
        not extraction_run.get("extraction_run_id")
        or identity_run.get("input_extraction_run_id") != extraction_run["extraction_run_id"]
        or identity_run.get("input_documents_sha256")
        != extraction_run["output_sha256"]["documents.jsonl"]
    ):
        raise RelationCandidateError("identity extraction lineage mismatch")
    endpoint_aliases, endpoint_aliases_sha256 = _load_endpoint_aliases(
        endpoint_aliases_path,
        catalog["snapshot_cutoff"],
        catalog_sha256,
        aliases,
    )

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "document_relation_candidates.jsonl"
    counts = {"relation_assertions": 0, "resolved_target": 0, "unresolved_target": 0}
    started_at = _utc_now()
    relation_candidates_run_id = str(uuid.uuid4())
    seen_assertions: set[str] = set()
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=output_dir, delete=False) as file:
        temporary_path = Path(file.name)
        try:
            with assertions_path.open(encoding="utf-8") as assertions:
                for line_number, line in enumerate(assertions, 1):
                    try:
                        assertion = json.loads(line)
                    except json.JSONDecodeError as error:
                        raise RelationCandidateError(
                            f"invalid relation assertion JSON at {assertions_path}:{line_number}"
                        ) from error
                    if not isinstance(assertion, dict) or not all(
                        isinstance(assertion.get(field), str) and assertion[field].strip()
                        for field in (
                            "assertion_id",
                            "source_subject_id",
                            "artifact_id",
                            "artifact_locator",
                        )
                    ):
                        raise RelationCandidateError(
                            f"invalid assertion fields at line {line_number}"
                        )
                    if assertion["assertion_id"] in seen_assertions:
                        raise RelationCandidateError(
                            f"duplicate assertion_id at line {line_number}"
                        )
                    seen_assertions.add(assertion["assertion_id"])
                    source_external_id = _external_id(assertion.get("source_subject_id"))
                    source = aliases.get(source_external_id or "")
                    if not source:
                        raise RelationCandidateError(
                            f"source VBPL alias is unavailable at {assertions_path}:{line_number}"
                        )
                    if source.get("artifact_id") != assertion["artifact_id"]:
                        raise RelationCandidateError(
                            f"source artifact mismatch at line {line_number}"
                        )
                    target_external_id = _external_id(assertion.get("target_subject_id"))
                    target = aliases.get(target_external_id or "")

                    resolved_target_external_id = None
                    endpoint_resolution_basis = None
                    target_document_id = None

                    if target:
                        resolved_target_external_id = target_external_id
                        target_document_id = target["entity_id"]
                        endpoint_resolution_status = "RESOLVED_EXTERNAL_ALIAS"
                        endpoint_resolution_basis = "DIRECT_EXTERNAL_ALIAS"
                    elif target_external_id and target_external_id in endpoint_aliases:
                        alias_entry = endpoint_aliases[target_external_id]
                        target_number_raw = assertion.get("target_number_raw")
                        if _normalized_number(target_number_raw) != _normalized_number(
                            alias_entry["expected_document_number"]
                        ):
                            raise RelationCandidateError(
                                f"expected_document_number mismatch for legacy ID {target_external_id}: "
                                f"expected {alias_entry['expected_document_number']}, got {target_number_raw}"
                            )
                        canonical_id = alias_entry["canonical_external_id"]
                        canonical_target = aliases.get(canonical_id)
                        if not canonical_target:
                            raise RelationCandidateError(
                                f"canonical ID không tồn tại trong external_aliases.jsonl: {canonical_id}"
                            )
                        resolved_target_external_id = canonical_id
                        target_document_id = canonical_target["entity_id"]
                        endpoint_resolution_status = "RESOLVED_EXTERNAL_ALIAS"
                        endpoint_resolution_basis = "VERSIONED_OFFICIAL_ALIAS"
                    else:
                        endpoint_resolution_status = "UNRESOLVED_EXTERNAL_ALIAS"

                    counts["relation_assertions"] += 1
                    counts["resolved_target" if target_document_id else "unresolved_target"] += 1
                    _write_line(
                        file,
                        {
                            "relation_candidate_id": _stable_id(
                                "relation-candidate",
                                assertion.get("assertion_id"),
                                source["entity_id"],
                                target_document_id,
                            ),
                            "assertion_id": assertion.get("assertion_id"),
                            "source_document_id": source["entity_id"],
                            "source_external_id": source_external_id,
                            "target_document_id": target_document_id,
                            "target_external_id": target_external_id,
                            "resolved_target_external_id": resolved_target_external_id,
                            "target_number_raw": assertion.get("target_number_raw"),
                            "target_title_raw": assertion.get("target_title_raw"),
                            "relation_type_raw": assertion.get("relation_type_raw"),
                            "reference_provisions_raw": assertion.get("reference_provisions_raw"),
                            "is_root_document_raw": assertion.get("is_root_document_raw"),
                            "is_consolidated_document_raw": assertion.get(
                                "is_consolidated_document_raw"
                            ),
                            "artifact_id": assertion.get("artifact_id"),
                            "artifact_locator": assertion.get("artifact_locator"),
                            "endpoint_resolution_status": endpoint_resolution_status,
                            "endpoint_resolution_basis": endpoint_resolution_basis,
                            "verification_status": "CANDIDATE",
                        },
                    )
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            temporary_path.unlink(missing_ok=True)
            raise
    temporary_path.replace(output_path)
    run = {
        "schema_version": 1,
        "relation_candidates_run_id": relation_candidates_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "extraction_dir": extraction_dir.as_posix(),
        "identity_dir": identity_dir.as_posix(),
        "input_relation_assertions_sha256": extraction_run["output_sha256"][
            "relation_assertions.jsonl"
        ],
        "input_external_aliases_sha256": identity_run["output_sha256"]["external_aliases.jsonl"],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "counts": counts,
        "output_sha256": {output_path.name: _sha256(output_path)},
    }
    if endpoint_aliases_path is not None:
        run["endpoint_aliases_path"] = Path(endpoint_aliases_path).as_posix()
        run["endpoint_aliases_sha256"] = endpoint_aliases_sha256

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
    parser.add_argument("extraction_dir")
    parser.add_argument("identity_dir")
    parser.add_argument("output_dir")
    parser.add_argument(
        "--endpoint-aliases",
        dest="endpoint_aliases",
        default=None,
        help="Đường dẫn đến file cấu hình alias điểm cuối",
    )
    args = parser.parse_args(argv)
    try:
        result = build_relation_candidates(
            args.catalog,
            args.extraction_dir,
            args.identity_dir,
            args.output_dir,
            endpoint_aliases_path=args.endpoint_aliases,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
