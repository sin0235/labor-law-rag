"""Cạnh quan hệ giữa văn bản lấy thẳng từ `references` của vbpl, không duyệt từng cạnh.

Mã loại và tên theo bảng đã dùng ở lớp cũ (`cross_document/domain_relations.py::_RAW_CONTEXT_TYPES`).
Cạnh có hướng từ văn bản chứa `references` tới `targetDocument`; `referenceProvisions` giữ nguyên để dựng cạnh
cấp Điều khi có.
"""

from __future__ import annotations

RELATION_TYPES = {
    1: "REPEALS",
    3: "LEGAL_BASIS",
    4: "REFERENCES",
    6: "CORRECTS",
    7: "CONSOLIDATES",
    8: "GUIDES_APPLICATION",
    9: "DETAILS_OR_GUIDES",
    10: "AMENDS",
    12: "REPLACES",
    14: "EXPLAINS",
}


def document_relations(source_id: str, record: dict) -> list[dict]:
    """`record` là `payload["data"]`; mã loại lạ giữ nguyên dạng `TYPE_<mã>` thay vì bỏ."""
    edges = []
    for item in record.get("references") or []:
        target = item.get("targetDocument") or {}
        code = item.get("referenceType")
        edges.append(
            {
                "source_id": source_id,
                "source_number": record.get("docNum"),
                "target_id": target.get("id"),
                "target_number": target.get("docNum"),
                "type": RELATION_TYPES.get(code, f"TYPE_{code}"),
                "provisions": item.get("referenceProvisions"),
            }
        )
    return edges
