"""Tra exact-reference lookup để tạo seed candidates."""

from __future__ import annotations

import json
import re
from pathlib import Path

from labor_law_rag.indexing.metadata import (
    MetadataIndexError,
    _build_lookup,
    _read_json,
    _sha256,
    normalize_reference_key,
)

_REFERENCE_TABLES = (
    "document_number",
    "structure_label",
    "structure_path",
    "document_structure",
)
_STRUCTURE_PART = re.compile(r"^[A-Z][A-Z_]*:[^\s>:]+$")


class ExactReferenceError(ValueError):
    """Lỗi QueryPlan hoặc artifact exact-reference không hợp lệ."""


def _load_exact_reference_index(
    metadata_dir: str | Path,
    namespace: str,
) -> tuple[list[dict], dict]:
    """Nạp metadata và lookup sau khi kiểm tra lineage, checksum và row mapping."""
    metadata_dir = Path(metadata_dir)
    try:
        manifest = _read_json(metadata_dir / "index_manifest.json", "metadata index manifest")
        lookup = _read_json(metadata_dir / "exact_reference_lookup.json", "exact-reference lookup")
    except MetadataIndexError as error:
        raise ExactReferenceError(str(error)) from error

    if (
        namespace != "expand"
        or manifest.get("schema_version") != 1
        or manifest.get("status") != "SUCCEEDED"
        or manifest.get("index_type") != "METADATA_EXACT"
        or manifest.get("namespace") != namespace
        or lookup.get("schema_version") != 1
        or lookup.get("index_type") != "EXACT_REFERENCE"
        or lookup.get("namespace") != namespace
        or lookup.get("snapshot_cutoff") != manifest.get("snapshot_cutoff")
    ):
        raise ExactReferenceError("metadata index hoặc exact-reference lookup sai lineage")

    outputs = manifest.get("output_sha256")
    if not isinstance(outputs, dict):
        raise ExactReferenceError("metadata index manifest thiếu output_sha256")
    for name in ("metadata.jsonl", "exact_reference_lookup.json"):
        path = metadata_dir / name
        if not path.is_file() or outputs.get(name) != _sha256(path):
            raise ExactReferenceError(f"checksum {name} không khớp manifest")

    try:
        lines = (metadata_dir / "metadata.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ExactReferenceError("không đọc được metadata.jsonl") from error

    snapshot_cutoff = manifest.get("snapshot_cutoff")
    if not isinstance(snapshot_cutoff, str) or not snapshot_cutoff:
        raise ExactReferenceError("metadata index thiếu snapshot_cutoff hợp lệ")
    rows: list[dict] = []
    seen_unit_ids: set[str] = set()
    for line_number, line in enumerate(lines, start=1):
        try:
            row = json.loads(line)
        except json.JSONDecodeError as error:
            raise ExactReferenceError(f"metadata dòng {line_number} không phải JSON") from error
        if (
            not isinstance(row, dict)
            or type(row.get("row_id")) is not int
            or row["row_id"] != line_number - 1
            or not isinstance(row.get("unit_id"), str)
            or not row["unit_id"]
            or row["unit_id"] in seen_unit_ids
            or not isinstance(row.get("source_entity_id"), str)
            or not row["source_entity_id"]
            or row.get("snapshot_cutoff") != snapshot_cutoff
        ):
            raise ExactReferenceError(f"metadata dòng {line_number} sai schema hoặc thứ tự")
        seen_unit_ids.add(row["unit_id"])
        rows.append(row)
    if not rows:
        raise ExactReferenceError("metadata index rỗng")

    references = lookup.get("references")
    if not isinstance(references, dict) or any(
        not isinstance(references.get(name), dict) for name in _REFERENCE_TABLES
    ):
        raise ExactReferenceError("exact-reference lookup thiếu bảng references")
    for name in _REFERENCE_TABLES:
        index = references[name]
        for row_ids in index.values():
            if (
                not isinstance(row_ids, list)
                or any(type(row_id) is not int for row_id in row_ids)
                or row_ids != sorted(set(row_ids))
                or any(row_id < 0 or row_id >= len(rows) for row_id in row_ids)
            ):
                raise ExactReferenceError("exact-reference lookup có row_id ngoài metadata")
    try:
        expected = _build_lookup(rows, namespace, snapshot_cutoff)
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        raise ExactReferenceError("metadata thiếu thông tin tạo exact-reference lookup") from error
    if lookup != expected:
        raise ExactReferenceError("exact-reference lookup không khớp tài liệu/cấu trúc metadata")
    return rows, lookup


def _row_ids(index: dict, key: str) -> set[int]:
    value = index.get(key, [])
    return set(value)


def _validated_query_references(
    query_plan: dict,
) -> tuple[list[str], list[tuple[str | None, list[str]]]]:
    """Kiểm tra phần explicit references mà Query Compiler đã tạo."""
    if not isinstance(query_plan, dict):
        raise ExactReferenceError("QueryPlan phải là object")
    document_refs = query_plan.get("explicit_document_refs")
    provision_refs = query_plan.get("explicit_provision_refs")
    if not isinstance(document_refs, list) or not isinstance(provision_refs, list):
        raise ExactReferenceError("QueryPlan thiếu explicit reference arrays")
    unresolved = query_plan.get("unresolved_fields", [])
    if not isinstance(unresolved, list) or any(not isinstance(item, dict) for item in unresolved):
        raise ExactReferenceError("QueryPlan có unresolved_fields sai schema")

    documents: list[str] = []
    for ref in document_refs:
        number = ref.get("number") if isinstance(ref, dict) else None
        if not isinstance(number, str) or not number.strip():
            raise ExactReferenceError("explicit_document_refs sai schema")
        documents.append(normalize_reference_key(number))

    provisions: list[tuple[str | None, list[str]]] = []
    for ref in provision_refs:
        path = ref.get("path") if isinstance(ref, dict) else None
        document_number = ref.get("document_number") if isinstance(ref, dict) else None
        if (
            not isinstance(path, list)
            or not path
            or not all(isinstance(part, str) and _STRUCTURE_PART.fullmatch(part) for part in path)
            or (
                document_number is not None
                and (not isinstance(document_number, str) or not document_number.strip())
            )
        ):
            raise ExactReferenceError("explicit_provision_refs sai schema")
        if (
            document_number is None
            and ref.get("source_span") is not None
            and any(
                item.get("field") == "document_number"
                and item.get("reason") == "AMBIGUOUS_PROVISION_SCOPE"
                and item.get("source_span") == ref.get("source_span")
                for item in unresolved
            )
        ):
            continue
        provisions.append(
            (
                normalize_reference_key(document_number) if document_number else None,
                [normalize_reference_key(part) for part in path],
            )
        )
    return documents, provisions


def _record_matches(
    matches: dict[int, dict],
    row_ids: set[int],
    score: float,
    reference_key: str,
    eligible_row_ids: set[int],
) -> None:
    for row_id in row_ids & eligible_row_ids:
        current = matches.setdefault(row_id, {"score": score, "keys": set()})
        current["score"] = max(current["score"], score)
        current["keys"].add(reference_key)


def retrieve_exact_reference_seeds(
    query_plan: dict,
    metadata_dir: str | Path,
    *,
    namespace: str = "expand",
    eligible_row_ids: set[int] | None = None,
    limit: int = 100,
) -> list[dict]:
    """Resolve explicit references thành exact seeds theo thứ tự tất định."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ExactReferenceError("limit phải nằm trong khoảng 1..100")

    metadata, lookup = _load_exact_reference_index(metadata_dir, namespace)
    allowed = set(range(len(metadata))) if eligible_row_ids is None else eligible_row_ids
    if (
        not isinstance(allowed, set)
        or any(type(row_id) is not int for row_id in allowed)
        or any(row_id < 0 or row_id >= len(metadata) for row_id in allowed)
    ):
        raise ExactReferenceError("eligible_row_ids không hợp lệ")

    document_refs, provision_refs = _validated_query_references(query_plan)
    references = lookup["references"]
    matches: dict[int, dict] = {}
    provision_rows_by_document: dict[str, set[int]] = {}

    for document_number, path in provision_refs:
        path_key = ">".join(path)
        reference_key = f"provision:{document_number or '*'}:{path_key}"
        if document_number is None:
            direct = _row_ids(references["structure_path"], path_key)
        else:
            direct = _row_ids(references["document_structure"], f"{document_number}::{path_key}")
        _record_matches(
            matches,
            direct,
            float(2 * len(path) + (document_number is not None)),
            reference_key,
            allowed,
        )
        resolved_rows = set(direct)

        label_sets = [_row_ids(references["structure_label"], part) for part in path]
        hierarchical = set.intersection(*label_sets)
        if document_number is not None:
            hierarchical &= _row_ids(references["document_number"], document_number)
        resolved_rows.update(hierarchical)
        _record_matches(
            matches,
            hierarchical,
            float(len(path) + (document_number is not None)),
            reference_key,
            allowed,
        )

        # B0 chỉ lập index ở cấp Điều; lùi dần về ancestor gần nhất khi query
        # nêu Khoản/Điểm nhưng không có row cấu trúc chi tiết tương ứng.
        if not direct and not hierarchical:
            for prefix_length in range(len(path) - 1, 0, -1):
                ancestor_path = path[:prefix_length]
                ancestor_key = ">".join(ancestor_path)
                if document_number is None:
                    ancestor_matches = _row_ids(references["structure_path"], ancestor_key)
                else:
                    ancestor_matches = _row_ids(
                        references["document_structure"],
                        f"{document_number}::{ancestor_key}",
                    )
                if ancestor_matches:
                    resolved_rows.update(ancestor_matches)
                    _record_matches(
                        matches,
                        ancestor_matches,
                        float(2 * prefix_length + (document_number is not None)),
                        reference_key,
                        allowed,
                    )
                    break
        if document_number is not None:
            provision_rows_by_document.setdefault(document_number, set()).update(resolved_rows)

    for document_number in document_refs:
        document_rows = _row_ids(references["document_number"], document_number)
        # Số văn bản đã bind Điều/Khoản là qualifier, không phải yêu cầu lấy toàn văn bản.
        if document_number in provision_rows_by_document:
            document_rows &= provision_rows_by_document[document_number]
        _record_matches(
            matches,
            document_rows,
            1.0,
            f"document:{document_number}",
            allowed,
        )

    ordered_candidates = sorted(
        matches,
        key=lambda row_id: (-matches[row_id]["score"], metadata[row_id]["unit_id"], row_id),
    )
    best_by_source_entity: dict[str, int] = {}
    for row_id in ordered_candidates:
        source_entity_id = metadata[row_id]["source_entity_id"]
        current = best_by_source_entity.get(source_entity_id)
        if current is None or (
            matches[row_id]["score"] > matches[current]["score"]
            or (
                matches[row_id]["score"] == matches[current]["score"]
                and metadata[row_id]["unit_id"] < metadata[current]["unit_id"]
            )
        ):
            best_by_source_entity[source_entity_id] = row_id
    ordered_row_ids = sorted(
        best_by_source_entity.values(),
        key=lambda row_id: (-matches[row_id]["score"], metadata[row_id]["unit_id"], row_id),
    )[:limit]
    return [
        {
            "channel": "exact_reference",
            "rank": rank,
            "row_id": row_id,
            "unit_id": metadata[row_id]["unit_id"],
            "source_entity_id": metadata[row_id]["source_entity_id"],
            "score": float(matches[row_id]["score"]),
            "matched_reference_keys": sorted(matches[row_id]["keys"]),
        }
        for rank, row_id in enumerate(ordered_row_ids, start=1)
    ]
