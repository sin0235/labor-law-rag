"""Dựng metadata index và exact-reference lookup từ logical retrieval units."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path

_ALLOWED_NAMESPACES = frozenset({"expand"})
_ALLOWED_UNIT_TYPES = frozenset(
    {"PROVISION_VERSION", "LEGISLATIVE_ACTION", "RELATION_SUMMARY", "IDENTITY_AUX"}
)
_DOCUMENT_NUMBER = re.compile(r"^\s*(\d{1,4}(?:[/-][A-Za-zÀ-ỹĐđ0-9]+)+)")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_LEGACY_FIELDS = (
    "token_count",
    "token_count" + "_status",
    "index" + "_status",
    "normative" + "_gold_eligible",
    "normative" + "_gold_status",
)
_STRING_FIELDS = (
    "unit_id",
    "snapshot_cutoff",
    "source_entity_type",
    "source_entity_id",
    "unit_type",
    "context_header",
    "text_raw",
    "retrieval_text",
    "content_hash",
    "verification_status",
)


class MetadataIndexError(ValueError):
    """Lỗi input hoặc lineage khi dựng metadata index."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path, label: str) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise MetadataIndexError(f"không đọc được {label}: {path}") from error
    if not isinstance(value, dict):
        raise MetadataIndexError(f"{label} phải là object JSON: {path}")
    return value


def _load_verified_run(units_path: Path) -> tuple[dict, str, str]:
    """Đọc run của logical units và kiểm tra lineage trước khi dùng output."""
    if not units_path.is_file():
        raise MetadataIndexError(f"không tìm thấy logical units: {units_path}")
    run_path = units_path.parent / "run.json"
    if not run_path.is_file():
        raise MetadataIndexError(f"không tìm thấy run.json: {run_path}")
    run = _read_json(run_path, "run.json")
    if run.get("schema_version") != 2 or run.get("status") != "SUCCEEDED":
        raise MetadataIndexError("run.json chưa ở trạng thái SUCCEEDED hoặc sai schema")
    snapshot_cutoff = run.get("snapshot_cutoff")
    if not isinstance(snapshot_cutoff, str):
        raise MetadataIndexError("run.json thiếu snapshot_cutoff")
    output_sha256 = run.get("output_sha256")
    expected_units_sha256 = (
        output_sha256.get("logical_retrieval_units.jsonl")
        if isinstance(output_sha256, dict)
        else None
    )
    actual_units_sha256 = _sha256(units_path)
    if expected_units_sha256 != actual_units_sha256:
        raise MetadataIndexError("checksum logical_retrieval_units.jsonl không khớp run.json")
    return run, snapshot_cutoff, actual_units_sha256


def _namespace(path: Path, label: str) -> str:
    matches = [name for name in _ALLOWED_NAMESPACES if name in path.resolve().parts]
    if len(matches) != 1:
        raise MetadataIndexError(f"không xác định được namespace của {label}: {path}")
    return matches[0]


def _validate_namespace(paths: tuple[tuple[Path, str], ...], namespace: str) -> None:
    if namespace not in _ALLOWED_NAMESPACES:
        raise MetadataIndexError(f"namespace không hợp lệ: {namespace}")
    for path, label in paths:
        if _namespace(path, label) != namespace:
            raise MetadataIndexError(f"namespace của {label} không khớp: cần {namespace}")


def _validate_output_directory(output_dir: Path, inputs: tuple[Path, ...]) -> None:
    """Chặn publisher ghi đè input hoặc đi qua thư mục symlink."""
    if any(path.is_symlink() for path in (output_dir, *output_dir.parents)):
        raise MetadataIndexError("output directory không được chứa symlink")
    output = output_dir.resolve()
    for path in inputs:
        source = path.resolve()
        if (
            output == source
            or output in source.parents
            or (path.is_dir() and source in output.parents)
        ):
            raise MetadataIndexError("output directory không được trùng hoặc bao chứa input")


def _validate_unit(row: object, line_number: int, snapshot_cutoff: str) -> dict:
    if not isinstance(row, dict):
        raise MetadataIndexError(f"logical unit dòng {line_number} sai schema")
    # Đọc được schema cũ trong migration nhưng không mang cờ dead sang index mới.
    for field in _LEGACY_FIELDS:
        row.pop(field, None)
    missing = [field for field in _STRING_FIELDS if not isinstance(row.get(field), str)]
    if missing:
        raise MetadataIndexError(
            f"logical unit dòng {line_number} sai schema, thiếu field: {', '.join(missing)}"
        )
    if row["unit_type"] not in _ALLOWED_UNIT_TYPES:
        raise MetadataIndexError(f"logical unit dòng {line_number} có unit_type không hợp lệ")
    for field in ("provenance", "temporal"):
        if not isinstance(row.get(field), dict):
            raise MetadataIndexError(f"logical unit dòng {line_number} sai schema ở {field}")
    for field in ("normative_retrieval_eligible",):
        if type(row.get(field)) is not bool:
            raise MetadataIndexError(f"logical unit dòng {line_number} sai schema ở {field}")
    if row["snapshot_cutoff"] != snapshot_cutoff:
        raise MetadataIndexError(f"logical unit dòng {line_number} khác snapshot_cutoff")
    if not _SHA256.fullmatch(row["content_hash"]):
        raise MetadataIndexError(f"logical unit dòng {line_number} có content_hash không hợp lệ")
    expected_content_hash = hashlib.sha256(row["retrieval_text"].encode("utf-8")).hexdigest()
    if row["content_hash"] != expected_content_hash:
        raise MetadataIndexError(f"logical unit dòng {line_number} có content_hash sai")
    return row


def _load_units(path: Path, snapshot_cutoff: str) -> tuple[list[dict], str]:
    if not path.is_file():
        raise MetadataIndexError(f"không tìm thấy logical units: {path}")
    rows: list[dict] = []
    seen: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise MetadataIndexError(f"không đọc được logical units: {path}") from error
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise MetadataIndexError(f"logical unit dòng {line_number} không phải JSON") from error
        row = _validate_unit(row, line_number, snapshot_cutoff)
        if row["unit_id"] in seen:
            raise MetadataIndexError(f"logical unit trùng unit_id: {row['unit_id']}")
        seen.add(row["unit_id"])
        rows.append(row)
    if not rows:
        raise MetadataIndexError("logical units rỗng")
    return sorted(rows, key=lambda row: row["unit_id"]), _sha256(path)


def _load_index_metadata(
    units_path: Path,
    metadata_dir: Path,
    namespace: str,
    unit_ids: list[str],
    units_sha256: str,
) -> tuple[dict, list[dict]]:
    """Kiểm tra metadata index khớp với đúng logical units đầu vào."""
    manifest_path = metadata_dir / "index_manifest.json"
    manifest = _read_json(manifest_path, "metadata index manifest")
    if (
        manifest.get("schema_version") != 1
        or manifest.get("status") != "SUCCEEDED"
        or manifest.get("index_type") != "METADATA_EXACT"
        or manifest.get("namespace") != namespace
    ):
        raise MetadataIndexError("metadata index manifest chưa hợp lệ")
    input_units = (manifest.get("inputs") or {}).get("logical_retrieval_units.jsonl")
    if not isinstance(input_units, dict) or (
        Path(str(input_units.get("path"))).resolve() != units_path.resolve()
        or input_units.get("sha256") != units_sha256
    ):
        raise MetadataIndexError("metadata index không cùng logical units input")
    metadata_path = metadata_dir / "metadata.jsonl"
    expected_sha256 = (manifest.get("output_sha256") or {}).get("metadata.jsonl")
    if not metadata_path.is_file() or _sha256(metadata_path) != expected_sha256:
        raise MetadataIndexError("checksum metadata.jsonl không khớp metadata index manifest")
    try:
        rows = [
            json.loads(line)
            for line in metadata_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except (OSError, json.JSONDecodeError) as error:
        raise MetadataIndexError(f"không đọc được metadata.jsonl: {metadata_path}") from error
    if (
        any(
            not isinstance(row, dict)
            or type(row.get("row_id")) is not int
            or not isinstance(row.get("unit_id"), str)
            for row in rows
        )
        or [row["row_id"] for row in rows] != list(range(len(rows)))
        or [row["unit_id"] for row in rows] != unit_ids
    ):
        raise MetadataIndexError("metadata row_id/unit_id không khớp logical units")
    if not rows or manifest.get("snapshot_cutoff") != rows[0].get("snapshot_cutoff"):
        raise MetadataIndexError("metadata index khác snapshot_cutoff hoặc rỗng")
    return manifest, rows


def _file_hashes(directory: Path) -> dict[str, str]:
    return {
        path.relative_to(directory).as_posix(): _sha256(path)
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def _publish_index(stage: Path, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    expected = {path.relative_to(stage) for path in stage.rglob("*") if path.is_file()}
    for path in output_dir.rglob("*"):
        if path.is_file() and path.relative_to(output_dir) not in expected:
            path.unlink()
    for source in sorted(stage.rglob("*")):
        if source.is_file():
            destination = output_dir / source.relative_to(stage)
            destination.parent.mkdir(parents=True, exist_ok=True)
            source.replace(destination)


def normalize_reference_key(value: str) -> str:
    """Chuẩn hóa khóa tham chiếu dùng chung cho index và retrieval."""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _document_reference(value: str) -> dict[str, str | None]:
    value = value.strip()
    match = _DOCUMENT_NUMBER.search(value)
    if match is None:
        return {"number": None, "title": value or None}
    title = value[match.end() :].strip()
    title = re.sub(r"^[—–-]\s*", "", title)
    return {"number": match.group(1), "title": title or None}


def _parse_header(value: str) -> tuple[dict | None, list[dict], dict]:
    primary_document: dict | None = None
    references: list[dict] = []
    structure_path: list[str] = []
    for line in value.splitlines():
        line = line.strip()
        if line.startswith("[DOCUMENT] "):
            primary_document = _document_reference(line.removeprefix("[DOCUMENT] "))
        elif line.startswith("[SOURCE] "):
            references.append(
                {"role": "SOURCE", **_document_reference(line.removeprefix("[SOURCE] "))}
            )
        elif line.startswith("[TARGET] "):
            references.append(
                {"role": "TARGET", **_document_reference(line.removeprefix("[TARGET] "))}
            )
        elif line.startswith("[STRUCTURE] "):
            structure_path = re.findall(
                r"\b[A-Z][A-Z_]*:[^\s>]+", line.removeprefix("[STRUCTURE] ")
            )
    return (
        primary_document,
        references,
        {"path": structure_path, "path_text": " > ".join(structure_path)},
    )


def _metadata_row(row_id: int, unit: dict) -> dict:
    document, references, structure = _parse_header(unit["context_header"])
    return {
        "row_id": row_id,
        "unit_id": unit["unit_id"],
        "snapshot_cutoff": unit["snapshot_cutoff"],
        "source_entity_type": unit["source_entity_type"],
        "source_entity_id": unit["source_entity_id"],
        "unit_type": unit["unit_type"],
        "document": document,
        "document_references": references,
        "structure": structure,
        "verification_status": unit["verification_status"],
        "normative_retrieval_eligible": unit["normative_retrieval_eligible"],
        "provenance": unit["provenance"],
        "temporal": unit["temporal"],
        "content_hash": unit["content_hash"],
    }


def _add_reference(index: dict[str, list[int]], key: str, row_id: int) -> None:
    if key:
        index.setdefault(key, []).append(row_id)


def _build_lookup(rows: list[dict], namespace: str, snapshot_cutoff: str) -> dict:
    references: dict[str, dict[str, list[int]]] = {
        "document_number": {},
        "structure_label": {},
        "structure_path": {},
        "document_structure": {},
    }
    for row in rows:
        row_id = row["row_id"]
        documents = []
        if row["document"] is not None:
            documents.append(row["document"])
        documents.extend(row["document_references"])
        path = row["structure"]["path"]
        normalized_path = ">".join(normalize_reference_key(part) for part in path)
        if normalized_path:
            _add_reference(references["structure_path"], normalized_path, row_id)
        for part in path:
            _add_reference(references["structure_label"], normalize_reference_key(part), row_id)
        for document in documents:
            number = document.get("number")
            if not isinstance(number, str):
                continue
            normalized_number = normalize_reference_key(number)
            _add_reference(references["document_number"], normalized_number, row_id)
            if normalized_path:
                _add_reference(
                    references["document_structure"],
                    f"{normalized_number}::{normalized_path}",
                    row_id,
                )
    for index in references.values():
        for row_ids in index.values():
            row_ids[:] = sorted(set(row_ids))
    return {
        "schema_version": 1,
        "index_type": "EXACT_REFERENCE",
        "namespace": namespace,
        "snapshot_cutoff": snapshot_cutoff,
        "references": references,
    }


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"


def _atomic_write(path: Path, content: str) -> None:
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, delete=False
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def build_metadata_index(
    units_path: str | Path,
    catalog_path: str | Path,
    output_dir: str | Path,
    namespace: str,
) -> dict:
    """Dựng metadata index cho đúng một namespace đã chọn."""
    units_path = Path(units_path)
    catalog_path = Path(catalog_path)
    output_dir = Path(output_dir)
    _validate_namespace(
        ((units_path, "logical units"), (catalog_path, "catalog"), (output_dir, "output")),
        namespace,
    )
    _validate_output_directory(
        output_dir, (units_path, catalog_path, units_path.parent / "run.json")
    )
    run, snapshot_cutoff, actual_units_sha256 = _load_verified_run(units_path)
    catalog_sha256 = run.get("catalog_sha256")
    if not isinstance(snapshot_cutoff, str) or not isinstance(catalog_sha256, str):
        raise MetadataIndexError("run.json thiếu snapshot_cutoff hoặc catalog_sha256")
    actual_catalog_sha256 = _sha256(catalog_path)
    if catalog_sha256 != actual_catalog_sha256:
        raise MetadataIndexError("catalog_sha256 không khớp catalog input")
    catalog = _read_json(catalog_path, "catalog")
    if catalog.get("snapshot_cutoff") != snapshot_cutoff:
        raise MetadataIndexError("catalog khác snapshot_cutoff trong run.json")
    units, _ = _load_units(units_path, snapshot_cutoff)
    run_path = units_path.parent / "run.json"
    metadata = [_metadata_row(row_id, unit) for row_id, unit in enumerate(units)]
    lookup = _build_lookup(metadata, namespace, snapshot_cutoff)
    output_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = output_dir / "metadata.jsonl"
    lookup_path = output_dir / "exact_reference_lookup.json"
    manifest_path = output_dir / "index_manifest.json"
    metadata_content = "".join(_json(row) for row in metadata)
    lookup_content = _json(lookup)
    _atomic_write(metadata_path, metadata_content)
    _atomic_write(lookup_path, lookup_content)
    manifest = {
        "schema_version": 1,
        "status": "SUCCEEDED",
        "index_type": "METADATA_EXACT",
        "namespace": namespace,
        "snapshot_cutoff": snapshot_cutoff,
        "catalog_sha256": catalog_sha256,
        "source_run_id": run.get("logical_units_run_id"),
        "inputs": {
            "catalog.json": {"path": catalog_path.resolve().as_posix(), "sha256": catalog_sha256},
            "logical_retrieval_units.jsonl": {
                "path": units_path.resolve().as_posix(),
                "sha256": actual_units_sha256,
            },
            "run.json": {"path": run_path.resolve().as_posix(), "sha256": _sha256(run_path)},
        },
        "counts": {
            "metadata_rows": len(metadata),
            "exact_document_numbers": len(lookup["references"]["document_number"]),
            "exact_structure_labels": len(lookup["references"]["structure_label"]),
            "exact_structure_paths": len(lookup["references"]["structure_path"]),
            "exact_document_structures": len(lookup["references"]["document_structure"]),
            "unit_types": dict(sorted(Counter(row["unit_type"] for row in metadata).items())),
        },
        "output_sha256": {
            "metadata.jsonl": _sha256(metadata_path),
            "exact_reference_lookup.json": _sha256(lookup_path),
        },
    }
    _atomic_write(manifest_path, _json(manifest))
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("units_path")
    parser.add_argument("catalog_path")
    parser.add_argument("output_dir")
    parser.add_argument("--namespace", required=True, choices=sorted(_ALLOWED_NAMESPACES))
    args = parser.parse_args(argv)
    try:
        build_metadata_index(args.units_path, args.catalog_path, args.output_dir, args.namespace)
    except MetadataIndexError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
