"""Tái phân tích tập văn bản đã chọn và hợp nhất vào structure parent đã xác minh."""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from labor_law_rag.ingestion.acquire import load_catalog
from labor_law_rag.parsing import structure as structure_parser
from labor_law_rag.parsing.structure import (
    StructureParsingError,
    _identity_documents,
    parse_structure,
)

_CORE_OUTPUTS = ("document_parse_status.jsonl", "structure_candidates.jsonl")
_ROW_KEY_FIELDS = ("document_id", "document_candidate_id", "artifact_id")


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_bytes())
    except (OSError, json.JSONDecodeError) as error:
        raise StructureParsingError(f"JSON không hợp lệ: {path}") from error
    if not isinstance(value, dict):
        raise StructureParsingError(f"JSON phải là object: {path}")
    return value


def _iter_jsonl(path: Path):
    with path.open("rb") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.endswith(b"\n"):
                raise StructureParsingError(f"JSONL thiếu newline: {path}:{line_number}")
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise StructureParsingError(f"JSONL không hợp lệ: {path}:{line_number}") from error
            if not isinstance(row, dict):
                raise StructureParsingError(f"JSONL row phải là object: {path}:{line_number}")
            yield row, line


def _read_jsonl(path: Path) -> list[tuple[dict, bytes]]:
    return list(_iter_jsonl(path))


def _row_key(row: dict, source: Path) -> tuple[str, str, str]:
    f0, f1, f2 = _ROW_KEY_FIELDS
    v0, v1, v2 = row.get(f0), row.get(f1), row.get(f2)
    if not (
        isinstance(v0, str) and v0 and isinstance(v1, str) and v1 and isinstance(v2, str) and v2
    ):
        raise StructureParsingError(f"thiếu khóa document row: {source}")
    return v0, v1, v2


def _write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _status_index(
    rows: list[tuple[dict, bytes]], expected_keys: set[tuple[str, str, str]], source: Path
) -> dict[tuple[str, str, str], tuple[dict, bytes]]:
    indexed = {}
    for row, line in rows:
        key = _row_key(row, source)
        if key in indexed:
            raise StructureParsingError(f"document status row bị trùng: {key}")
        indexed[key] = row, line
    if indexed.keys() != expected_keys:
        raise StructureParsingError(f"document status thiếu/thừa ID: {source}")
    return indexed


def _candidate_status_keys(statuses) -> set[tuple[str, str, str]]:
    """Node PDF bind companion nguồn, status vẫn giữ artifact identity chính."""
    return {
        (
            row["document_id"],
            row["document_candidate_id"],
            row.get("source_artifact_id") or row["artifact_id"],
        )
        for row, _ in statuses
        if row.get("parse_status") != "DUPLICATE_DOCUMENT_SKIPPED"
    }


def _validate_candidates(
    path: Path,
    expected_sha256: str,
    allowed_keys: set[tuple[str, str, str]],
) -> None:
    digest = hashlib.sha256()
    node_ids = set()
    for row, line in _iter_jsonl(path):
        digest.update(line)
        node_id = row.get("node_candidate_id")
        if not isinstance(node_id, str) or not node_id or node_id in node_ids:
            raise StructureParsingError(f"structure candidate ID thiếu hoặc bị trùng: {path}")
        node_ids.add(node_id)
        key = _row_key(row, path)
        if key not in allowed_keys:
            raise StructureParsingError(f"structure row không khớp identity/status: {key}")
    if digest.hexdigest() != expected_sha256:
        raise StructureParsingError(f"checksum structure candidates không khớp: {path}")


def _merge_status_rows(
    parent_rows: list[tuple[dict, bytes]],
    selected_rows: list[tuple[dict, bytes]],
    selected_ids: set[str],
) -> list[tuple[dict, bytes]]:
    replacements: dict[str, list[tuple[dict, bytes]]] = defaultdict(list)
    for row, line in selected_rows:
        replacements[row["document_id"]].append((row, line))
    merged = []
    inserted = set()
    for row, line in parent_rows:
        document_id = row["document_id"]
        if document_id in selected_ids:
            if document_id not in inserted:
                merged.extend(replacements[document_id])
                inserted.add(document_id)
        else:
            merged.append((row, line))
    if inserted != selected_ids:
        raise StructureParsingError("selected document status không khớp parent")
    return merged


def _merge_candidates(
    parent_path: Path,
    output_path: Path,
    selected_rows: list[tuple[dict, bytes]],
    selected_ids: set[str],
    parent_sha256: str,
) -> tuple[int, set[tuple[str, str, str]]]:
    replacements: dict[str, list[tuple[dict, bytes]]] = defaultdict(list)
    for row, line in selected_rows:
        replacements[row["document_id"]].append((row, line))
    inserted = set()
    parent_node_ids = set()
    merged_node_ids = set()
    merged_keys = set()
    digest = hashlib.sha256()
    count = 0

    def write_selected(document_id: str, output) -> None:
        nonlocal count
        for row, line in replacements[document_id]:
            node_id = row["node_candidate_id"]
            if node_id in merged_node_ids:
                raise StructureParsingError(f"structure candidate ID bị trùng sau merge: {node_id}")
            merged_node_ids.add(node_id)
            merged_keys.add(_row_key(row, output_path))
            output.write(line)
            count += 1

    with parent_path.open("rb") as source, output_path.open("wb") as output:
        for line_number, line in enumerate(source, 1):
            digest.update(line)
            if not line.endswith(b"\n"):
                raise StructureParsingError(f"JSONL thiếu newline: {parent_path}:{line_number}")
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise StructureParsingError(
                    f"JSONL không hợp lệ: {parent_path}:{line_number}"
                ) from error
            key = _row_key(row, parent_path)
            node_id = row.get("node_candidate_id")
            if not isinstance(node_id, str) or not node_id or node_id in parent_node_ids:
                raise StructureParsingError(
                    f"parent structure candidate ID bị trùng: {parent_path}"
                )
            parent_node_ids.add(node_id)
            document_id = key[0]
            if document_id in selected_ids:
                if document_id not in inserted:
                    write_selected(document_id, output)
                    inserted.add(document_id)
                continue
            if node_id in merged_node_ids:
                raise StructureParsingError(f"structure candidate ID bị trùng sau merge: {node_id}")
            merged_node_ids.add(node_id)
            merged_keys.add(key)
            output.write(line)
            count += 1
        if digest.hexdigest() != parent_sha256:
            raise StructureParsingError(
                f"parent structure checksum đổi trong lúc merge: {parent_path}"
            )
        for document_id in sorted(selected_ids - inserted):
            write_selected(document_id, output)
    return count, merged_keys


def _counts(
    identity_by_key: dict[tuple[str, str, str], dict],
    statuses: list[tuple[dict, bytes]],
    candidate_keys: set[tuple[str, str, str]],
    candidate_count: int,
) -> dict:
    active_statuses = [
        (row, _row_key(row, Path("document_parse_status.jsonl")))
        for row, _ in statuses
        if row.get("parse_status") != "DUPLICATE_DOCUMENT_SKIPPED"
    ]
    parsed_documents = {key[:2] for key in candidate_keys}
    return {
        "documents": len(statuses),
        "documents_with_embedded_fulltext": sum(
            bool(identity_by_key[key].get("has_embedded_fulltext")) for _, key in active_statuses
        ),
        "documents_parsed": sum(key[:2] in parsed_documents for _, key in active_statuses),
        "documents_parsed_from_companion_pdf": sum(
            row.get("parse_status") == "PARSED_PDF_FALLBACK" for row, _ in active_statuses
        ),
        "documents_without_structure": sum(
            row.get("parse_status") == "NO_STRUCTURE" for row, _ in active_statuses
        ),
        "documents_without_embedded_fulltext": sum(
            not identity_by_key[key].get("has_embedded_fulltext") for _, key in active_statuses
        ),
        "structure_candidates": candidate_count,
        "documents_requiring_structure_review": sum(
            bool(row.get("requires_structure_review")) for row, _ in statuses
        ),
    }


def reparse_selected(
    catalog_path: str | Path,
    manifest_path: str | Path,
    identity_dir: str | Path,
    parent_structure_dir: str | Path,
    output_dir: str | Path,
    document_ids: Iterable[str],
    *,
    official_html_document_ids: Iterable[str] = (),
) -> dict:
    """Tái phân tích đúng các document ID đã có trong identity đã xác minh."""

    started_at = _utc_now()
    catalog_path = Path(catalog_path)
    manifest_path = Path(manifest_path)
    identity_dir = Path(identity_dir)
    parent_dir = Path(parent_structure_dir)
    output_dir = Path(output_dir).resolve()
    if isinstance(document_ids, str):
        raise StructureParsingError("document_ids phải là tập ID")
    requested_ids = list(document_ids)
    if (
        not requested_ids
        or any(not isinstance(value, str) or not value for value in requested_ids)
        or len(set(requested_ids)) != len(requested_ids)
    ):
        raise StructureParsingError("document_ids phải không rỗng, hợp lệ và duy nhất")
    selected_ids = set(requested_ids)
    html_ids = set(official_html_document_ids)
    if not html_ids <= selected_ids:
        raise StructureParsingError("HTML source selection phải nằm trong document_ids")

    for source_dir in (identity_dir.resolve(), parent_dir.resolve()):
        if (
            output_dir == source_dir
            or output_dir.is_relative_to(source_dir)
            or source_dir.is_relative_to(output_dir)
        ):
            raise StructureParsingError("output_dir không được chồng lấp input")
    if output_dir.exists():
        raise FileExistsError(f"output_dir đã tồn tại: {output_dir}")

    catalog, catalog_sha256 = load_catalog(catalog_path)
    manifest_bytes = manifest_path.read_bytes()
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    manifest = json.loads(manifest_bytes)
    if (
        not isinstance(manifest, dict)
        or manifest.get("snapshot_cutoff") != catalog["snapshot_cutoff"]
    ):
        raise StructureParsingError("catalog và source manifest khác snapshot_cutoff")

    identity_run, identity_documents = _identity_documents(identity_dir, catalog_sha256)
    identity_run_path = identity_dir / "run.json"
    identity_run_sha256 = _sha256(identity_run_path)
    identity_documents_path = identity_dir / "documents.jsonl"
    identity_documents_bytes = identity_documents_path.read_bytes()
    identity_documents_sha256 = hashlib.sha256(identity_documents_bytes).hexdigest()
    if (
        identity_run.get("snapshot_cutoff") != catalog["snapshot_cutoff"]
        or identity_documents_sha256 != identity_run["output_sha256"]["documents.jsonl"]
    ):
        raise StructureParsingError("identity không khớp catalog hoặc checksum")
    identity_rows = _read_jsonl(identity_documents_path)
    if [row for row, _ in identity_rows] != identity_documents:
        raise StructureParsingError("identity documents đổi trong lúc đọc")
    identity_by_key = {}
    for row, _ in identity_rows:
        key = _row_key(row, identity_documents_path)
        if key in identity_by_key:
            raise StructureParsingError(f"identity document row bị trùng: {key}")
        identity_by_key[key] = row
    identity_keys = set(identity_by_key)
    identity_ids = {key[0] for key in identity_keys}
    unknown_ids = selected_ids - identity_ids
    if unknown_ids:
        raise StructureParsingError(f"unknown document IDs: {sorted(unknown_ids)}")
    selected_identity_keys = {key for key in identity_keys if key[0] in selected_ids}

    parent_run_path = parent_dir / "run.json"
    parent_run_bytes = parent_run_path.read_bytes()
    parent_run_sha256 = hashlib.sha256(parent_run_bytes).hexdigest()
    parent_run = _read_json(parent_run_path)
    if (
        parent_run.get("status") != "SUCCEEDED"
        or parent_run.get("snapshot_cutoff") != catalog["snapshot_cutoff"]
        or parent_run.get("catalog_sha256") != catalog_sha256
        or parent_run.get("manifest_sha256") != manifest_sha256
        or parent_run.get("input_identity_run_id") != identity_run.get("identity_run_id")
        or parent_run.get("input_identity_documents_sha256") != identity_documents_sha256
    ):
        raise StructureParsingError("parent run không khớp catalog/manifest/identity hiện tại")
    parent_output_sha256 = parent_run.get("output_sha256")
    if not isinstance(parent_output_sha256, dict) or any(
        not isinstance(parent_output_sha256.get(name), str) for name in _CORE_OUTPUTS
    ):
        raise StructureParsingError("parent run thiếu checksum core output")

    parent_status_path = parent_dir / _CORE_OUTPUTS[0]
    parent_status_bytes = parent_status_path.read_bytes()
    if hashlib.sha256(parent_status_bytes).hexdigest() != parent_output_sha256[_CORE_OUTPUTS[0]]:
        raise StructureParsingError(f"parent checksum không khớp: {parent_status_path}")
    parent_status_rows = _read_jsonl(parent_status_path)
    parent_status_by_key = _status_index(parent_status_rows, identity_keys, parent_status_path)
    parent_active_keys = _candidate_status_keys(parent_status_by_key.values())
    parent_candidates_path = parent_dir / _CORE_OUTPUTS[1]
    _validate_candidates(
        parent_candidates_path,
        parent_output_sha256[_CORE_OUTPUTS[1]],
        parent_active_keys,
    )

    selected_identity_rows = [
        (row, line) for row, line in identity_rows if row["document_id"] in selected_ids
    ]
    selected_identity_bytes = b"".join(line for _, line in selected_identity_rows)
    selected_identity_sha256 = hashlib.sha256(selected_identity_bytes).hexdigest()
    selected_identity_started_at = _utc_now()

    output_dir.parent.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir()
    try:
        selected_identity_dir = output_dir / "selected_identity"
        selected_identity_dir.mkdir()
        selected_identity_documents_path = selected_identity_dir / "documents.jsonl"
        selected_identity_documents_path.write_bytes(selected_identity_bytes)
        selected_identity_run = {
            "schema_version": 1,
            "identity_run_id": str(uuid.uuid4()),
            "snapshot_cutoff": catalog["snapshot_cutoff"],
            "catalog_sha256": catalog_sha256,
            "started_at": selected_identity_started_at,
            "ended_at": _utc_now(),
            "status": "SUCCEEDED",
            "counts": {"documents": len(selected_identity_rows)},
            "output_sha256": {"documents.jsonl": selected_identity_sha256},
            "selection": {
                "source_identity_run_id": identity_run["identity_run_id"],
                "source_identity_run_sha256": identity_run_sha256,
                "source_identity_documents_sha256": identity_documents_sha256,
                "document_ids": sorted(selected_ids),
            },
        }
        _write_json(selected_identity_dir / "run.json", selected_identity_run)

        selected_structure_dir = output_dir / "selected_structure"
        source_options = {}
        if html_ids:
            # View lọc giữ nguyên bytes parent để dùng hợp đồng chọn HTML native.
            selected_parent = output_dir / "selected_parent"
            selected_parent.mkdir()
            subset_statuses = [
                (r, line) for r, line in parent_status_rows if r["document_id"] in selected_ids
            ]
            (selected_parent / _CORE_OUTPUTS[0]).write_bytes(
                b"".join(line for _, line in subset_statuses)
            )
            with (selected_parent / _CORE_OUTPUTS[1]).open("wb") as stream:
                for row, line in _iter_jsonl(parent_candidates_path):
                    if row["document_id"] in selected_ids:
                        stream.write(line)
            _write_json(
                selected_parent / "run.json",
                {
                    **parent_run,
                    "structure_run_id": str(uuid.uuid4()),
                    "input_identity_run_id": selected_identity_run["identity_run_id"],
                    "input_identity_documents_sha256": selected_identity_sha256,
                    "counts": {"documents": len(selected_identity_rows)},
                    "output_sha256": {
                        name: _sha256(selected_parent / name) for name in _CORE_OUTPUTS
                    },
                    "derived_view": {
                        "parent_run_sha256": parent_run_sha256,
                        "document_ids": sorted(selected_ids),
                        "method": "BYTE_PRESERVING_IDENTITY_SUBSET",
                    },
                },
            )
            source_options = {
                "official_html_document_ids": html_ids,
                "parent_structure_dir": selected_parent,
            }
        parse_structure(
            catalog_path,
            manifest_path,
            selected_identity_dir,
            selected_structure_dir,
            **source_options,
        )
        selected_structure_run_path = selected_structure_dir / "run.json"
        selected_structure_run = _read_json(selected_structure_run_path)
        selected_structure_run_sha256 = _sha256(selected_structure_run_path)
        if (
            selected_structure_run.get("status") != "SUCCEEDED"
            or selected_structure_run.get("catalog_sha256") != catalog_sha256
            or selected_structure_run.get("manifest_sha256") != manifest_sha256
            or selected_structure_run.get("input_identity_run_id")
            != selected_identity_run["identity_run_id"]
            or selected_structure_run.get("input_identity_documents_sha256")
            != selected_identity_sha256
        ):
            raise StructureParsingError("selected structure run không khớp input đã chọn")
        selected_output_sha256 = selected_structure_run.get("output_sha256")
        if not isinstance(selected_output_sha256, dict):
            raise StructureParsingError("selected structure run thiếu output checksum")
        for name in _CORE_OUTPUTS:
            path = selected_structure_dir / name
            if (
                not isinstance(selected_output_sha256.get(name), str)
                or _sha256(path) != selected_output_sha256[name]
            ):
                raise StructureParsingError(f"selected structure checksum không khớp: {path}")

        selected_status_path = selected_structure_dir / _CORE_OUTPUTS[0]
        selected_status_rows = _read_jsonl(selected_status_path)
        selected_status_by_key = _status_index(
            selected_status_rows, selected_identity_keys, selected_status_path
        )
        selected_active_keys = _candidate_status_keys(selected_status_by_key.values())
        selected_candidates_path = selected_structure_dir / _CORE_OUTPUTS[1]
        selected_candidates = _read_jsonl(selected_candidates_path)
        selected_candidate_ids = set()
        for row, _ in selected_candidates:
            node_id = row.get("node_candidate_id")
            key = _row_key(row, selected_candidates_path)
            if (
                not isinstance(node_id, str)
                or not node_id
                or node_id in selected_candidate_ids
                or key not in selected_active_keys
            ):
                raise StructureParsingError(f"selected structure row thiếu/trùng ID: {key}")
            selected_candidate_ids.add(node_id)

        merged_status_rows = _merge_status_rows(
            parent_status_rows, selected_status_rows, selected_ids
        )
        merged_status_path = output_dir / _CORE_OUTPUTS[0]
        merged_status_path.write_bytes(b"".join(line for _, line in merged_status_rows))
        merged_candidate_count, merged_candidate_keys = _merge_candidates(
            parent_candidates_path,
            output_dir / _CORE_OUTPUTS[1],
            selected_candidates,
            selected_ids,
            parent_output_sha256[_CORE_OUTPUTS[1]],
        )
        if not merged_candidate_keys <= _candidate_status_keys(merged_status_rows):
            raise StructureParsingError("merged structure candidate không có document status")

        counts = _counts(
            identity_by_key,
            merged_status_rows,
            merged_candidate_keys,
            merged_candidate_count,
        )
        output_sha256 = {name: _sha256(output_dir / name) for name in _CORE_OUTPUTS}
        run = {
            "schema_version": 1,
            "structure_run_id": str(uuid.uuid4()),
            "snapshot_cutoff": catalog["snapshot_cutoff"],
            "catalog_path": catalog_path.as_posix(),
            "catalog_sha256": catalog_sha256,
            "manifest_path": manifest_path.as_posix(),
            "manifest_sha256": manifest_sha256,
            "input_source_manifest_sha256": manifest_sha256,
            "identity_dir": identity_dir.as_posix(),
            "input_identity_run_id": identity_run.get("identity_run_id"),
            "input_identity_documents_sha256": identity_documents_sha256,
            "started_at": started_at,
            "ended_at": _utc_now(),
            "status": "SUCCEEDED",
            "counts": counts,
            "output_sha256": output_sha256,
            "incremental_reparse": {
                "parent_structure_dir": parent_dir.as_posix(),
                "parent_run_sha256": parent_run_sha256,
                "parent_core_sha256": {name: parent_output_sha256[name] for name in _CORE_OUTPUTS},
                "selected_identity_run_sha256": _sha256(selected_identity_dir / "run.json"),
                "selected_identity_documents_sha256": selected_identity_sha256,
                "selected_structure_run_sha256": selected_structure_run_sha256,
                "selected_document_ids": sorted(selected_ids),
                "official_html_document_ids": sorted(html_ids),
                "script_sha256": _sha256(Path(__file__)),
                "parser_sha256": _sha256(Path(structure_parser.__file__)),
            },
        }
        _write_json(output_dir / "run.json", run)
        return run
    except Exception:
        shutil.rmtree(output_dir, ignore_errors=True)
        raise
