"""Phân giải định danh văn bản theo hướng thận trọng từ các ứng viên VBPL đã xác minh."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing.vbpl import _sha256, _stable_id, _text, _write_line


class IdentityResolutionError(ValueError):
    """Không thể phân giải các ứng viên đã trích xuất theo ảnh chụp đã xác minh."""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _normalized(value: object) -> str | None:
    value = _text(value)
    if not value:
        return None
    value = re.sub(r"\s*/\s*", "/", value)
    value = re.sub(r"\s*-\s*", "-", value)
    return value.casefold()


def _identity_key(document: dict) -> tuple[str | None, ...]:
    return (
        _normalized(document.get("number_normalized")),
        _normalized(document.get("issue_date")),
        _normalized(document.get("type_raw")),
        _normalized(document.get("issuer_name_raw")),
    )


def _signature(document: dict) -> tuple[str | None, ...]:
    return (
        *_identity_key(document),
        _normalized(document.get("title")),
    )


def _canonical_key(identity_key: tuple[str | None, ...]) -> str:
    return json.dumps(identity_key, ensure_ascii=False, separators=(",", ":"))


def _read_documents(path: Path) -> list[dict]:
    documents = []
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            try:
                document = json.loads(line)
            except json.JSONDecodeError as error:
                raise IdentityResolutionError(
                    f"invalid document JSON at {path}:{line_number}"
                ) from error
            if not isinstance(document, dict) or not isinstance(
                document.get("document_candidate_id"), str
            ):
                raise IdentityResolutionError(
                    f"document candidate ID is required at {path}:{line_number}"
                )
            documents.append(document)
    if not documents:
        raise IdentityResolutionError("extraction produced no document candidates")
    return documents


def _verified_extraction(extraction_dir: Path, catalog_sha256: str) -> tuple[dict, list[dict]]:
    run_path = extraction_dir / "run.json"
    document_path = extraction_dir / "documents.jsonl"
    try:
        run = json.loads(run_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise IdentityResolutionError(f"invalid extraction run: {run_path}") from error
    if not isinstance(run, dict):
        raise IdentityResolutionError(f"invalid extraction run: {run_path}")
    expected_sha256 = run.get("output_sha256", {}).get("documents.jsonl")
    if (
        run.get("status") != "SUCCEEDED"
        or run.get("catalog_sha256") != catalog_sha256
        or not isinstance(expected_sha256, str)
        or not document_path.is_file()
        or _sha256(document_path) != expected_sha256
    ):
        raise IdentityResolutionError(
            "extraction documents are not a verified catalog-matching output"
        )
    return run, _read_documents(document_path)


def _conflict_candidate(document: dict, document_id: str) -> dict:
    number, issue_date, document_type, issuer, title = _signature(document)
    return {
        "document_candidate_id": document["document_candidate_id"],
        "document_id": document_id,
        "artifact_id": document.get("artifact_id"),
        "signature": {
            "number_normalized": number,
            "issue_date": issue_date,
            "document_type": document_type,
            "issuer_name": issuer,
            "title": title,
        },
    }


def resolve_identity(
    catalog_path: str | Path, extraction_dir: str | Path, output_dir: str | Path
) -> dict:
    """Ghi mã định danh văn bản xác định, bí danh nguồn và các xung đột chưa được phân giải."""

    catalog, catalog_sha256 = load_catalog(catalog_path)
    extraction_dir = Path(extraction_dir)
    extraction_run, documents = _verified_extraction(extraction_dir, catalog_sha256)

    grouped: dict[str, list[dict]] = defaultdict(list)
    for document in documents:
        number = _normalized(document.get("number_normalized"))
        group_key = number or f"missing:{document['document_candidate_id']}"
        grouped[group_key].append(document)

    resolved: dict[str, dict] = {}
    conflicts = []
    for group_key, members in grouped.items():
        identity_keys: dict[tuple[str | None, ...], list[dict]] = defaultdict(list)
        for document in members:
            identity_keys[_identity_key(document)].append(document)
        complete = all(all(value is not None for value in key) for key in identity_keys)
        if not group_key.startswith("missing:") and complete:
            for identity_key, key_members in identity_keys.items():
                document_id = _stable_id("document", *identity_key)
                signatures = {_signature(document) for document in key_members}
                identity_status = (
                    "UNIQUE_NUMBER"
                    if len(members) == 1
                    else "UNIQUE_COMPOSITE_KEY"
                    if len(identity_keys) > 1
                    else "EXACT_DUPLICATE"
                    if len(signatures) == 1
                    else "COMPOSITE_KEY_MATCH"
                )
                # Sắp xếp để bản ghi chuẩn (không lỗi gõ dấu cách ở số hiệu) làm canonical
                key_members.sort(
                    key=lambda doc: (
                        bool(re.search(r"\s/\s|\s/|/\s", doc.get("number_raw") or "")),
                        -(
                            int(doc["external_id"])
                            if (doc.get("external_id") or "").isdigit()
                            else 0
                        ),
                    )
                )
                for index, document in enumerate(key_members):
                    resolved[document["document_candidate_id"]] = {
                        "document_id": document_id,
                        "canonical_key": _canonical_key(identity_key),
                        "identity_status": identity_status,
                        "is_canonical": index == 0,
                    }
            continue

        reason = "MISSING_NUMBER" if group_key.startswith("missing:") else "INCOMPLETE_LEGAL_KEY"
        candidates = []
        for document in members:
            document_id = _stable_id("document", "unresolved", document["document_candidate_id"])
            resolved[document["document_candidate_id"]] = {
                "document_id": document_id,
                "canonical_key": None,
                "identity_status": "CONFLICT_UNRESOLVED",
                "is_canonical": False,
            }
            candidates.append(_conflict_candidate(document, document_id))
        conflicts.append(
            {
                "conflict_id": _stable_id("identity-conflict", group_key),
                "number_normalized": None if group_key.startswith("missing:") else group_key,
                "resolution_status": "CANDIDATE",
                "reason": reason,
                "candidates": candidates,
            }
        )

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    names = (
        "documents.jsonl",
        "external_aliases.jsonl",
        "identity_conflicts.jsonl",
        "static_alias_candidates.jsonl",
    )
    temporary_paths: dict[str, Path] = {}
    files = {}
    counts = {
        "documents": len(documents),
        "external_aliases": len(documents),
        "identity_conflicts": len(conflicts),
        "static_alias_candidates": 0,
    }
    started_at = _utc_now()
    identity_run_id = str(uuid.uuid4())

    try:
        for name in names:
            file = tempfile.NamedTemporaryFile(  # noqa: SIM115 - được đóng trong khối finally
                "w", encoding="utf-8", dir=output_dir, delete=False
            )
            files[name] = file
            temporary_paths[name] = Path(file.name)

        for document in documents:
            resolution = resolved[document["document_candidate_id"]]
            _write_line(files["documents.jsonl"], document | resolution)
            _write_line(
                files["external_aliases.jsonl"],
                {
                    "alias_id": _stable_id(
                        "alias",
                        "document",
                        "vbpl",
                        document.get("external_id"),
                        document.get("artifact_id"),
                    ),
                    "entity_type": "document",
                    "entity_id": resolution["document_id"],
                    "source": "vbpl",
                    "external_id": document.get("external_id"),
                    "external_label": document.get("number_raw"),
                    "artifact_id": document.get("artifact_id"),
                    "artifact_locator": document.get("artifact_locator"),
                    "verification_status": "SOURCE_ASSERTION",
                },
            )
        for conflict in conflicts:
            _write_line(files["identity_conflicts.jsonl"], conflict)

        for artifact in catalog["artifacts"]:
            if artifact["source"] == "vbpl" or not isinstance(artifact.get("document_key"), str):
                continue
            number = _normalized(artifact["document_key"])
            candidate_ids = sorted(
                {
                    resolved[document["document_candidate_id"]]["document_id"]
                    for document in grouped.get(number or "", [])
                }
            )
            match_status = (
                "CANDIDATE_UNIQUE_NUMBER"
                if len(candidate_ids) == 1
                else "AMBIGUOUS_NUMBER"
                if candidate_ids
                else "NO_VBPL_NUMBER_MATCH"
            )
            _write_line(
                files["static_alias_candidates.jsonl"],
                {
                    "candidate_id": _stable_id("static-alias-candidate", artifact["artifact_key"]),
                    "artifact_key": artifact["artifact_key"],
                    "source": artifact["source"],
                    "source_url": artifact["url"],
                    "locator": artifact.get("locator"),
                    "role": artifact.get("role"),
                    "document_key_raw": artifact["document_key"],
                    "document_key_normalized": number,
                    "candidate_document_ids": candidate_ids,
                    "match_status": match_status,
                    "verification_status": "CANDIDATE",
                },
            )
            counts["static_alias_candidates"] += 1

        for file in files.values():
            file.flush()
            os.fsync(file.fileno())
            file.close()
        files.clear()
        for name, temporary_path in temporary_paths.items():
            temporary_path.replace(output_dir / name)
    finally:
        for file in files.values():
            file.close()
        for path in temporary_paths.values():
            if path.exists():
                path.unlink()

    output_sha256 = {name: _sha256(output_dir / name) for name in names}
    run = {
        "schema_version": 1,
        "identity_run_id": identity_run_id,
        "snapshot_cutoff": catalog["snapshot_cutoff"],
        "catalog_path": Path(catalog_path).as_posix(),
        "catalog_sha256": catalog_sha256,
        "scope_config_sha256": catalog["catalog_lineage"]["scope_config_sha256"],
        "extraction_dir": extraction_dir.as_posix(),
        "input_extraction_run_id": extraction_run.get("extraction_run_id"),
        "input_documents_sha256": extraction_run["output_sha256"]["documents.jsonl"],
        "started_at": started_at,
        "ended_at": _utc_now(),
        "status": "SUCCEEDED",
        "counts": counts,
        "output_sha256": output_sha256,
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
    parser.add_argument("output_dir")
    args = parser.parse_args(argv)
    try:
        result = resolve_identity(args.catalog, args.extraction_dir, args.output_dir)
    except (OSError, ValueError) as error:
        parser.exit(1, f"error: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
