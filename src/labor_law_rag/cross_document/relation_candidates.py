"""Phân giải tham chiếu siêu dữ liệu VBPL thành ứng viên quan hệ văn bản theo hướng thận trọng."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _write_line


class RelationCandidateError(ValueError):
    """Đầu vào khẳng định hoặc định danh chưa phải đầu ra đã xác minh khớp danh mục."""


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


def build_relation_candidates(
    catalog_path: str | Path,
    extraction_dir: str | Path,
    identity_dir: str | Path,
    output_dir: str | Path,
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

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "document_relation_candidates.jsonl"
    counts = {"relation_assertions": 0, "resolved_target": 0, "unresolved_target": 0}
    started_at = _utc_now()
    relation_candidates_run_id = str(uuid.uuid4())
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
                    source_external_id = _external_id(assertion.get("source_subject_id"))
                    source = aliases.get(source_external_id or "")
                    if not source:
                        raise RelationCandidateError(
                            f"source VBPL alias is unavailable at {assertions_path}:{line_number}"
                        )
                    target_external_id = _external_id(assertion.get("target_subject_id"))
                    target = aliases.get(target_external_id or "")
                    counts["relation_assertions"] += 1
                    counts["resolved_target" if target else "unresolved_target"] += 1
                    _write_line(
                        file,
                        {
                            "relation_candidate_id": _stable_id(
                                "relation-candidate",
                                assertion.get("assertion_id"),
                                source["entity_id"],
                                target["entity_id"] if target else None,
                            ),
                            "assertion_id": assertion.get("assertion_id"),
                            "source_document_id": source["entity_id"],
                            "source_external_id": source_external_id,
                            "target_document_id": target["entity_id"] if target else None,
                            "target_external_id": target_external_id,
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
                            "endpoint_resolution_status": (
                                "RESOLVED_EXTERNAL_ALIAS" if target else "UNRESOLVED_EXTERNAL_ALIAS"
                            ),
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
    args = parser.parse_args(argv)
    try:
        result = build_relation_candidates(
            args.catalog, args.extraction_dir, args.identity_dir, args.output_dir
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
