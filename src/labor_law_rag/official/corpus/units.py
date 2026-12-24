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


_SENTENCE_ENDS = (". ", "; ", ": ", "? ", "! ")


def _cut_point(block: str) -> int:
    """Vị trí cắt khối dài: ưu tiên xuống dòng (ranh giới điểm), rồi cuối câu, rồi khoảng trắng, trong nửa sau của
    MAX_CHARS; không có thì cắt cứng tại MAX_CHARS (22/11/2026: trước đây chỉ cắt ở khoảng trắng, 23,6% phần bắt đầu
    giữa câu)."""
    low = MAX_CHARS // 2
    nl = block.rfind("\n", low, MAX_CHARS)
    if nl > 0:
        return nl
    best = max(block.rfind(end, low, MAX_CHARS - 1) for end in _SENTENCE_ENDS)
    if best > 0:
        return best + 1  # giữ dấu câu ở phần trước
    space = block.rfind(" ", low, MAX_CHARS)
    return space if space > 0 else MAX_CHARS


def split_text(row: dict) -> list[str]:
    """Tách văn bản của một Điều thành các phần không dài quá MAX_CHARS, ưu tiên ranh giới khoản, rồi đoạn.

    Dòng tên Điều luôn đi cùng khối đầu (22/11/2026: trước đây tên Điều bị tách thành phần riêng khi tên Điều cộng khoản 1
    dài quá MAX_CHARS, 12.152 phần chỉ gồm tên Điều); khối quá dài cắt theo `_cut_point`."""
    text = row["text"]
    if len(text) <= MAX_CHARS:
        return [text]
    blocks = []
    if row["clauses"]:
        for clause in row["clauses"]:
            lines = [f"{clause['label']}. {clause['text']}"]
            lines += [f"{p['label']}) {p['text']}" for p in clause["points"]]
            blocks.append("\n".join(lines))
        # phần đầu gồm tên Điều và câu dẫn trước khoản 1 (23/11/2026: trước đây chỉ lấy dòng tên Điều, 2.902 Điều dài
        # trên r8 mất câu dẫn như "Trong Nghị định này, các từ ngữ dưới đây được hiểu như sau:")
        body = "\n".join(blocks)
        head = text[: len(text) - len(body)].rstrip("\n") if text.endswith(body) else ""
        head = head or text.split("\n", 1)[0]
        blocks[0] = f"{head}\n{blocks[0]}"
    else:
        blocks = text.split("\n")
        if len(blocks) > 1:
            blocks[:2] = [f"{blocks[0]}\n{blocks[1]}"]
    parts, current = [], ""
    for block in blocks:
        while len(block) > MAX_CHARS:  # khối đơn lẻ quá dài
            cut = _cut_point(block)
            if current:
                parts.append(current)
                current = ""
            parts.append(block[:cut].rstrip())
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
    # Tên Điều cho mọi phần của Điều (22/11/2026, Toàn duyệt): trước đây phần #1 trở đi không biết thuộc Điều nào
    if row.get("kind") == "article":
        # bỏ hậu tố `~n` của nhãn lặp (bản đính kèm lặp số Điều): đó là khóa định danh nội bộ, text_raw ghi "Điều 1." (23/11/2026,
        # rà r8: 3.022 unit có "[ARTICLE] Điều 1~2." trong văn bản mã hóa)
        label = row["provision_id"].split(":", 2)[2].split("~", 1)[0]
        lines.append(f"[ARTICLE] Điều {label}. {row.get('heading') or ''}".strip())
    return "\n".join(lines)


def build(root: Path) -> dict:
    scope = set(json.loads((root / "scope_s3.json").read_text(encoding="utf-8"))["docs"])
    docs = {}
    with (root / "documents.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            d = json.loads(line)
            if d["id"] in scope:
                docs[d["id"]] = d
    # Sửa corpus có ghi nhận (22/11/2026, `scripts/official_v2/corpus/corpus_fixes.py plan`): bỏ văn bản theo loại và bản nạp
    # trùng; bản giữ của nhóm lệch hiệu lực dùng hiệu lực đã chọn (documents.jsonl, nguồn, giữ nguyên)
    fixes_path = root / "corpus_fixes.json"
    if fixes_path.exists():
        fixes = json.loads(fixes_path.read_text(encoding="utf-8"))
        for doc_id in [*fixes["drop_docs_by_type"], *fixes["dedup"]]:
            docs.pop(doc_id, None)
        for doc_id, v in fixes["validity_override"].items():
            if doc_id in docs:
                docs[doc_id] = {
                    **docs[doc_id],
                    "valid_from": v["valid_from"],
                    "valid_to": v["valid_to"],
                    "end_known": docs[doc_id]["end_known"] or v["valid_to"] is not None,
                }
    stats = collections.Counter()
    with (root / "units.jsonl").open("w", encoding="utf-8") as sink:
        for line in (root / "provisions.jsonl").open(encoding="utf-8"):
            row = json.loads(line)
            doc = docs.get(row["doc_id"])
            if doc is None or row["kind"] == "appendix":
                # appendix: nơi nhận, chữ ký, phụ lục tách khỏi Điều cuối (`body_end`), không vào corpus truy hồi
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
