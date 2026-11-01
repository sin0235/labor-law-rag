"""Tạo citation chuẩn từ corpus và chiếu context phẳng B0 hiện có."""

from __future__ import annotations

from labor_law_rag.generation.context import (
    GeneratorContextError,
    validate_generator_context,
    validate_source_window,
)


class CitationError(ValueError):
    """Lỗi liên kết citation với unit đã chọn từ corpus."""


def render_citations(context: dict, evidence_ids: list[str]) -> list[dict]:
    """Lấy citation nguyên trạng từ projection corpus, không dùng chuỗi do model tạo."""
    value = validate_generator_context(context)
    if not isinstance(evidence_ids, list) or any(
        not isinstance(item, str) for item in evidence_ids
    ):
        raise CitationError("evidence_ids phải là list chuỗi")
    if len(evidence_ids) != len(set(evidence_ids)):
        raise CitationError("evidence_ids có ID trùng")
    by_id = {row["evidence_id"]: row for row in value["evidence"]}
    if not set(evidence_ids) <= set(by_id):
        raise CitationError("claim trỏ tới evidence không có trong GeneratorContext")
    citations = []
    for evidence_id in by_id:
        if evidence_id not in evidence_ids:
            continue
        citations.append({"evidence_id": evidence_id, **by_id[evidence_id]["citation"]})
    return citations


def build_b0_context(retrieval_result: dict, retriever) -> tuple[dict, dict]:
    """Gắn citation nguồn và mốc người dùng nêu, không cấp graph/eligibility cho B0."""
    if not isinstance(retrieval_result, dict) or retrieval_result.get("system") != "B0":
        raise CitationError("cần kết quả retrieval B0")
    plan = retrieval_result.get("query_plan")
    selected = retrieval_result.get("context")
    if not isinstance(plan, dict) or not isinstance(selected, dict):
        raise CitationError("B0 thiếu QueryPlan hoặc context")
    generator_body = selected.get("generator_context")
    if not isinstance(generator_body, dict) or not isinstance(generator_body.get("evidence"), list):
        raise CitationError("B0 thiếu generator_context.evidence")
    selected_windows = selected.get("selected_windows")
    metadata_rows = getattr(retriever, "metadata_rows", None)
    units_by_id = getattr(retriever, "units_by_id", None)
    if (
        not isinstance(selected_windows, list)
        or not isinstance(metadata_rows, list)
        or not isinstance(units_by_id, dict)
    ):
        raise CitationError("retriever B0 thiếu metadata/unit registry đã kiểm tra")
    metadata_by_unit = {row.get("unit_id"): row for row in metadata_rows}
    windows_by_evidence = {row.get("evidence_id"): row for row in selected_windows}
    rows_by_evidence = {row.get("evidence_id"): row for row in generator_body["evidence"]}
    if len(windows_by_evidence) != len(selected_windows) or set(windows_by_evidence) != set(
        rows_by_evidence
    ):
        raise CitationError("B0 evidence ID mapping thiếu hoặc trùng")

    evidence = []
    audit_nodes = []
    citation_exclusions = []
    for row in generator_body["evidence"]:
        evidence_id = row.get("evidence_id")
        window = windows_by_evidence[evidence_id]
        unit_id = window.get("unit_id")
        unit = units_by_id.get(unit_id)
        metadata = metadata_by_unit.get(unit_id)
        if not isinstance(unit, dict) or not isinstance(metadata, dict):
            raise CitationError(f"B0 unit {unit_id} thiếu trong registry")
        if (
            not isinstance(row.get("text"), str)
            or not isinstance(unit.get("text_raw"), str)
            or not isinstance(unit.get("retrieval_text"), str)
            or row.get("text") != unit.get("retrieval_text")
            or (window.get("text") is not None and row.get("text") != window.get("text"))
            or metadata.get("source_entity_id") != unit.get("source_entity_id")
            or unit.get("unit_id") != unit_id
            or unit.get("version_id") != metadata.get("source_entity_id")
        ):
            raise CitationError(f"B0 evidence {evidence_id} sai row/unit mapping")
        source_window = {}
        coordinates = ("word_start", "word_end", "total_words")
        if set(coordinates) & set(unit):
            try:
                span = validate_source_window({field: unit.get(field) for field in coordinates})
            except GeneratorContextError as error:
                raise CitationError(str(error)) from error
            if (
                row.get("source_window") != span
                or len(unit["text_raw"].split()) != span["word_end"] - span["word_start"]
            ):
                raise CitationError(f"B0 source_window {evidence_id} khác unit nguồn")
            source_window = {"source_window": span}
        elif "source_window" in row:
            raise CitationError(f"B0 source_window {evidence_id} không có trong unit nguồn")
        document = metadata.get("document")
        structure = metadata.get("structure")
        path = structure.get("path") if isinstance(structure, dict) else None
        provenance = unit.get("provenance")
        if (
            not isinstance(document, dict)
            or not isinstance(path, list)
            or len(path) != 1
            or not isinstance(path[0], str)
            or not path[0].startswith("ARTICLE:")
            or not isinstance(provenance, dict)
            or not isinstance(provenance.get("official_source_url"), str)
            or not provenance["official_source_url"].startswith(("https://", "http://"))
            or not isinstance(document.get("title"), str)
            or not document["title"].strip()
            or not isinstance(unit.get("version_id"), str)
            or not unit["version_id"]
        ):
            citation_exclusions.append(
                {
                    "evidence_id": evidence_id,
                    "unit_id": unit_id,
                    "reason_code": "MISSING_SOURCE_CITATION",
                }
            )
            continue
        article = path[0][len("ARTICLE:") :].strip()
        document_number = document.get("number")
        if document_number is not None and (
            not isinstance(document_number, str) or not document_number.strip()
        ):
            raise CitationError(f"B0 unit {unit_id} có document_number sai schema")
        citation = {
            "document_number": document_number,
            "title": document.get("title"),
            "locator": f"Điều {article}",
            "version_id": unit.get("version_id"),
            "url": provenance.get("official_source_url"),
        }
        evidence.append(
            {"evidence_id": evidence_id, "text": row["text"], "citation": citation, **source_window}
        )
        audit_nodes.append(
            {
                "evidence_id": evidence_id,
                "unit_id": unit_id,
                "source_entity_id": unit["source_entity_id"],
                "content_hash": unit.get("content_hash"),
                "retrieval_text": unit.get("retrieval_text"),
                "provenance": provenance,
                "citation": citation,
                "text_raw": unit.get("text_raw"),
                "text": row["text"],
                **source_window,
            }
        )
    context = {
        "schema_version": 1,
        "system": "B0",
        "question": plan.get("question"),
        "legal_as_of": plan.get("legal_as_of"),
        "legal_interval": (
            {key: plan["legal_interval"].get(key) for key in ("start", "end")}
            if isinstance(plan.get("legal_interval"), dict)
            else None
        ),
        "case_facts": [
            {
                "fact_id": fact.get("case_fact_id"),
                "text": f"{fact.get('type', 'fact')}: {fact.get('value')}",
            }
            for fact in plan.get("case_facts", [])
        ],
        "issues": [],
        "evidence": evidence,
        "evidence_path": [],
    }
    try:
        context = validate_generator_context(context)
    except GeneratorContextError as error:
        raise CitationError(str(error)) from error
    if generator_body.get("text") is not None and not citation_exclusions:
        from labor_law_rag.generation.context import render_evidence_body

        if generator_body["text"] != render_evidence_body(context["evidence"]):
            raise CitationError("B0 selector text không khớp evidence body đã chọn")
    audit = {
        "schema_version": 1,
        "system": "B0",
        "status": (
            "READY"
            if selected.get("status") == "READY" and not citation_exclusions
            else "INSUFFICIENT_EVIDENCE"
        ),
        "reason_code": (
            "MISSING_SOURCE_CITATION"
            if citation_exclusions
            else "B0_CONTEXT_BUDGET_EXHAUSTED"
            if selected.get("status") == "BUDGET_EXHAUSTED"
            else "NO_RETRIEVAL_CANDIDATES"
            if not evidence
            else None
        ),
        "citation_exclusions": citation_exclusions,
        "query_plan": plan,
        "index_input_hashes": retrieval_result.get("index_input_hashes"),
        "evidence_nodes": audit_nodes,
        "generator_context": context,
    }
    return context, audit
