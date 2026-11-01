"""Phân vai seed và context của C1, tách khỏi quyết định temporal eligibility."""

import hashlib
from collections import Counter

from labor_law_rag.indexing.metadata import normalize_reference_key
from labor_law_rag.retrieval._ranking import eligible_rows
from labor_law_rag.retrieval.exact_reference import _validated_query_references


def source_context_text(unit: dict) -> str:
    """Chiếu lời dẫn đã bind cùng unit; nguyên văn để trích vẫn là text_raw."""
    raw, text = unit.get("text_raw"), unit.get("retrieval_text")
    if not isinstance(raw, str) or not raw.strip() or not isinstance(text, str):
        raise ValueError("unit thiếu nguyên văn hoặc retrieval_text")
    sources = unit.get("structural_context_sources", [])
    if not sources:
        if "\n[STRUCTURAL_CONTEXT]\n" in text:
            raise ValueError("context cấu trúc thiếu binding nguồn")
        return raw
    provenance = unit.get("provenance") or {}
    header, marker, body = text.partition("\n[TEXT] ")
    context = header.partition("\n[STRUCTURAL_CONTEXT]\n")[2]
    if (
        not isinstance(sources, list)
        or not marker
        or body != raw
        or not header.startswith("[DOCUMENT] ")
        or "\n[STRUCTURE] " not in header
        or hashlib.sha256(text.encode()).hexdigest() != unit.get("content_hash")
        or any(
            not isinstance(part, dict)
            or part.get("kind") not in {"HEADING", "DIRECT_CONTENT"}
            or not isinstance(part.get("text"), str)
            or not part["text"].strip()
            or part.get("verification_basis") != "SOURCE_BOUND_STRUCTURE"
            or any(
                not provenance.get(prov_key) or part.get(part_key) != provenance[prov_key]
                for part_key, prov_key in (
                    ("artifact_id", "artifact_id"),
                    ("artifact_sha256", "artifact_sha256"),
                    ("source_content_sha256", "source_content_hash"),
                )
            )
            for part in sources
        )
        or context != "\n".join(part["text"] for part in sources)
    ):
        raise ValueError("context cấu trúc khác binding nguồn hoặc body/hash unit")
    return text


def provision_retrieval_scope(query_plan: dict, metadata: list[dict], allowed: set[int]) -> dict:
    """Giữ unit quy phạm độc lập; chỉ lấy Điều cha làm seed khi hỏi trực tiếp."""
    allowed = eligible_rows(allowed, len(metadata), ValueError)
    documents, references = _validated_query_references(query_plan)
    rows = {row["row_id"]: row for row in metadata if row["row_id"] in allowed}
    parent_paths = set()
    for row in rows.values():
        path = row.get("structure", {}).get("path", [])
        provenance = row.get("provenance", {})
        artifact, content = provenance.get("artifact_id"), provenance.get("source_content_hash")
        if (
            row.get("unit_type") != "PROVISION_VERSION"
            or not path
            or not path[-1].startswith(("CLAUSE:", "POINT:"))
            or not artifact
            or not content
        ):
            continue
        for i, part in enumerate(path[:-1]):
            if part.startswith("ARTICLE:"):
                parent_paths.add((artifact, content, tuple(path[: i + 1])))

    selected, preserved, reasons = set(), [], Counter()
    for row_id, row in rows.items():
        path = row.get("structure", {}).get("path", [])
        provenance = row.get("provenance", {})
        reason = None
        if row.get("unit_type") == "PROVISION_VERSION" and path:
            kind = path[-1].split(":", 1)[0]
            if kind in {"PART", "CHAPTER", "SECTION", "SUBSECTION"}:
                reason = "STRUCTURAL_CONTEXT"
            elif (
                kind == "ARTICLE"
                and (
                    provenance.get("artifact_id"),
                    provenance.get("source_content_hash"),
                    tuple(path),
                )
                in parent_paths
            ):
                reason = "ARTICLE_PARENT_CONTEXT"
        direct = False
        if reason:
            number = (row.get("document") or {}).get("number")
            source_number = normalize_reference_key(number) if isinstance(number, str) else None
            normalized = [normalize_reference_key(part) for part in path]
            for document, target in references:
                document = document or (documents[0] if len(set(documents)) == 1 else None)
                if (document is None or document == source_number) and normalized[
                    -len(target) :
                ] == target:
                    direct = True
                    preserved.append(row_id)
                    break
        if reason and not direct:
            reasons[reason] += 1
        else:
            selected.add(row_id)
    return {
        "policy": "PROVISION_UNITS_WITH_SOURCE_BOUND_PARENT_CONTEXT_V1",
        "row_ids": selected,
        "source_allowed_rows": len(allowed),
        "rankable_rows": len(selected),
        "context_only_reason_counts": dict(sorted(reasons.items())),
        "preserved_reference_row_ids": sorted(preserved),
    }
