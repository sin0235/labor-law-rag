"""Chọn phạm vi corpus (S3) và dựng `units.jsonl` để index: mỗi đơn vị là một Điều hoặc một phần của Điều dài.

Phạm vi S3 = văn bản được câu trả lời Q&A trích, văn bản thuộc ngành hoặc cơ quan lao động, bảo hiểm, nội vụ, cùng
láng giềng một bước theo quan hệ có loại (căn cứ, sửa đổi, thay thế, bãi bỏ, hướng dẫn). Đơn vị dài được tách theo khoản
(hoặc theo đoạn) tới tối đa `MAX_CHARS` ký tự; mỗi đơn vị mang tiêu đề ngữ cảnh văn bản và đường dẫn cấu trúc.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

LABOR_MAJORS = {
    "Lao động - Thương binh và Xã hội",
    "Bảo Hiểm",
    "Bảo hiểm",
    "Bảo hiểm xã hội",
    "Nội vụ",
}
LABOR_AGENCY_WORDS = ("Bảo hiểm xã hội", "Lao động", "Nội vụ")
TYPED_RELATIONS = {"LEGAL_BASIS", "AMENDS", "REPLACES", "REPEALS", "DETAILS_OR_GUIDES"}
OFFICIAL_ONLY_TYPED = {
    "CODE_1",
    "CODE_7",
}  # mã loại chính thức có tác động pháp lý nhưng chưa rõ tên (xem relations_official.py)
MAX_CHARS = 1400
COMPILATION = "Văn bản hệ thống hóa"  # tập hợp văn bản, không phải quy phạm: không đưa vào corpus truy hồi trừ khi được trích


def select_scope(root: Path) -> dict:
    docs = {}
    with (root / "documents.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            d = json.loads(line)
            docs[d["id"]] = d
    cited = set()
    for line in (root / "gold_candidates.jsonl").open(encoding="utf-8"):
        for c in json.loads(line)["citations"]:
            cited.add(c["doc_id"])
    core = {
        i
        for i, d in docs.items()
        if (
            set(d["majors"]) & LABOR_MAJORS
            or any(w in (d["agency"] or "") for w in LABOR_AGENCY_WORDS)
        )
        and d.get("doc_type") != COMPILATION
    }
    base = cited | core
    neighbors = set()
    official = root / "relations_official.jsonl"
    # quan hệ chính thức (doc/{id}/diagram) nếu có, nếu không thì quan hệ suy từ nội dung
    for line in (official if official.exists() else root / "relations.jsonl").open(
        encoding="utf-8"
    ):
        e = json.loads(line)
        kind = e["type"]
        if kind not in TYPED_RELATIONS | OFFICIAL_ONLY_TYPED:
            continue
        # láng giềng chỉ tính quanh văn bản được Q&A trích (chứa gold); láng giềng của văn bản domain không được trích
        # không nối với câu hỏi nào nên không đo được gì (đo 18/11/2026: 2.248 văn bản, 72.404 unit)
        if e["source_id"] in cited:
            neighbors.add(e["target_id"])
        if e["target_id"] in cited and kind in ("AMENDS", "REPLACES", "DETAILS_OR_GUIDES"):
            neighbors.add(e["source_id"])
    neighbors = {i for i in neighbors if i in docs and docs[i].get("doc_type") != COMPILATION}
    scope = sorted(base | neighbors)
    result = {
        "rule": "S4",
        "cited_docs": len(cited),
        "core_docs": len(core),
        "neighbor_docs": len(neighbors - base),
        "tiers": {
            i: "cited" if i in cited else "domain" if i in core else "neighbor" for i in scope
        },
        "docs": scope,
    }
    (root / "scope_s3.json").write_text(
        json.dumps(result, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return {k: v for k, v in result.items() if k not in ("docs", "tiers")} | {
        "total_docs": len(scope)
    }


def split_text(row: dict) -> list[str]:
    """Tách văn bản của một Điều thành các phần không dài quá MAX_CHARS, ưu tiên ranh giới khoản, rồi đoạn."""
    text = row["text"]
    if len(text) <= MAX_CHARS:
        return [text]
    blocks = []
    if row["clauses"]:
        head = text.split("\n", 1)[0]
        blocks.append(head)
        for clause in row["clauses"]:
            lines = [f"{clause['label']}. {clause['text']}"]
            lines += [f"{p['label']}) {p['text']}" for p in clause["points"]]
            blocks.append("\n".join(lines))
    else:
        blocks = text.split("\n")
    parts, current = [], ""
    for block in blocks:
        while (
            len(block) > MAX_CHARS
        ):  # khối đơn lẻ quá dài: cắt theo ký tự tại khoảng trắng gần nhất
            cut = block.rfind(" ", 0, MAX_CHARS)
            cut = cut if cut > MAX_CHARS // 2 else MAX_CHARS
            if current:
                parts.append(current)
                current = ""
            parts.append(block[:cut])
            block = block[cut:].lstrip()
        if current and len(current) + len(block) + 1 > MAX_CHARS:
            parts.append(current)
            current = block
        else:
            current = f"{current}\n{block}" if current else block
    if current:
        parts.append(current)
    return parts


def header(doc: dict, row: dict) -> str:
    lines = [f"[DOCUMENT] {doc['number']} — {doc['title']}"]
    if row.get("chapter"):
        lines.append(f"[CHAPTER] {row['chapter']['label']}. {row['chapter']['title']}".strip())
    if row.get("section"):
        lines.append(f"[SECTION] {row['section']['label']}. {row['section']['title']}".strip())
    return "\n".join(lines)


def build(root: Path) -> dict:
    scope = set(json.loads((root / "scope_s3.json").read_text(encoding="utf-8"))["docs"])
    docs = {}
    with (root / "documents.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            d = json.loads(line)
            if d["id"] in scope:
                docs[d["id"]] = d
    stats = collections.Counter()
    with (root / "units.jsonl").open("w", encoding="utf-8") as sink:
        for line in (root / "provisions.jsonl").open(encoding="utf-8"):
            row = json.loads(line)
            doc = docs.get(row["doc_id"])
            if doc is None:
                continue
            parts = split_text(row)
            stats["provisions"] += 1
            for k, part in enumerate(parts):
                stats["units"] += 1
                sink.write(
                    json.dumps(
                        {
                            "unit_id": f"{row['provision_id']}#{k}",
                            "provision_id": row["provision_id"],
                            "article_key": row["article_key"],
                            "kind": row["kind"],
                            "doc_id": doc["id"],
                            "doc_number": doc["number"],
                            "doc_type": doc["doc_type"],
                            "issue_date": doc["issue_date"],
                            "valid_from": doc["valid_from"],
                            "valid_to": doc["valid_to"],
                            "eff_status": doc["eff_status"],
                            "end_known": doc["end_known"],
                            "part": k,
                            "n_parts": len(parts),
                            "heading": row["heading"],
                            "text_raw": part,
                            "retrieval_text": f"{header(doc, row)}\n{part}",
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    return dict(stats) | {"docs": len(docs)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(select_scope(args.root), ensure_ascii=False))
    print(json.dumps(build(args.root), ensure_ascii=False))


if __name__ == "__main__":
    main()
