"""Chuyển selected evidence của corpus v2 sang `GeneratorContext` của tầng sinh câu trả lời (26/11/2026).

Mỗi evidence là đúng unit đã được chọn; Điều dài bị tách phần thì locator ghi rõ phần được đưa vào. `version_id` là
`provision_id` trong corpus v2 (mỗi văn bản là một phiên bản). URL dựng theo mẫu `vbpl.vn/van-ban/chi-tiet/<slug>--<id>`;
trang phân giải theo id. Không suy hiệu lực: pool và selector đã lọc theo ngày hỏi.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from labor_law_rag.cross_document.adjudication import _slug
from labor_law_rag.generation.context import validate_generator_context


def source_url(document: Mapping) -> str:
    return (
        f"https://vbpl.vn/van-ban/chi-tiet/{_slug(document['title'], limit=512)}--{document['id']}"
    )


def _locator(unit: Mapping) -> str:
    if unit["kind"] != "article":
        label = "Toàn văn" if unit["kind"] == "whole" else "Phần văn bản"
    else:
        # hậu tố `~n` của nhãn lặp là khóa nội bộ, không phải số Điều
        label = f"Điều {unit['provision_id'].split(':', 2)[2].split('~', 1)[0]}"
    if unit["n_parts"] > 1:
        label += f" (phần {unit['part'] + 1}/{unit['n_parts']})"
    return label


def build_generator_context(
    question: str,
    query_time: str | None,
    units: Sequence[Mapping],
    documents: Mapping[str, Mapping],
    question_as_fact: bool = False,
) -> dict:
    """`units` theo đúng thứ tự selector chọn; thiếu metadata văn bản thì dừng.

    `question_as_fact` đưa nguyên câu hỏi làm tình tiết, để tầng trả lời được phép viết câu `APPLICATION`.
    """
    evidence = []
    for number, unit in enumerate(units, 1):
        document = documents.get(unit["doc_id"])
        if document is None:
            raise ValueError(f"thiếu metadata văn bản {unit['doc_id']}")
        evidence.append(
            {
                "evidence_id": f"E{number}",
                "text": unit["retrieval_text"],
                "citation": {
                    "document_number": document.get("number") or None,
                    "title": document["title"],
                    "locator": _locator(unit),
                    "version_id": unit["provision_id"],
                    "url": source_url(document),
                },
            }
        )
    context = {
        "schema_version": 1,
        "system": "C1",
        "question": question,
        "case_facts": [{"fact_id": "F1", "text": question}] if question_as_fact else [],
        "issues": [],
        "evidence": evidence,
        "evidence_path": [],
    }
    if query_time:
        context["legal_as_of"] = query_time
    return validate_generator_context(context)
