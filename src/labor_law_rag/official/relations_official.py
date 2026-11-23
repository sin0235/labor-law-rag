"""Quan hệ cấp văn bản CHÍNH THỨC từ `doc/{id}/diagram` của gateway vbpl, và cờ hết hiệu lực cấp Điều từ `doc/{id}/history`.

`diagram` trả hai chiều: `documentNamesByType` (quan hệ D tác động lên văn bản khác, mã loại) và `documentNamesBySource`
(văn bản khác tác động lên D). Hai chiều là cùng một tập quan hệ nhìn từ hai đầu, nên hợp lại rồi bỏ trùng theo
(nguồn, đích, mã). Mã loại được đối chiếu với trang "Lược đồ" của vbpl và với quan hệ suy từ nội dung (bảng nhầm lẫn
ngày 18/11/2026 trên 10.022 văn bản): chỉ mã có bằng chứng mới có tên; mã khác giữ dạng `CODE_n`, không đoán nghĩa.

`history` có `expiryProvisions` (danh sách Điều, Khoản, Điểm bị đánh dấu hết hiệu lực) nhưng không có ngày hết hiệu lực, có
mục lặp, và hệ thống có thể đặt lại trạng thái về "Còn hiệu lực" sau đó: chỉ dùng làm cờ, không dùng làm hiệu lực chuẩn.
"""

from __future__ import annotations

import argparse
import collections
import gzip
import json
import re
from pathlib import Path

TYPE_NAMES = {
    "3": "LEGAL_BASIS",  # D lấy S làm căn cứ ban hành (trang web: "Căn cứ ban hành")
    "4": "REFERENCES",  # D dẫn chiếu S ("Văn bản được dẫn chiếu")
    "9": "DETAILS_OR_GUIDES",  # D quy định chi tiết, hướng dẫn thi hành S ("được quy định chi tiết, hướng dẫn thi hành")
    "10": "AMENDS",  # D sửa đổi, bổ sung S (khớp 1.155 trên 3.065 cặp AMENDS suy từ nội dung)
    "12": "REPLACES",  # D thay thế S (khớp 1.283 trên 3.447 cặp REPLACES)
}
# nhóm có tác động pháp lý lên văn bản đích, dùng chọn láng giềng của văn bản được trích
TYPED_CODES = {"3", "9", "10", "12", "1", "7"}
EXPIRY_ARTICLE = re.compile(r"Điều\s+(\d+[a-zđ]?)", re.IGNORECASE)


def _read(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes()).decode("utf-8")).get("data") or {}


def official_relations(archive: Path) -> list[dict]:
    edges: dict[tuple[str, str, str], dict] = {}
    for path in sorted(archive.glob("*.json.gz")):
        doc_id = path.name[: -len(".json.gz")]
        data = _read(path)
        for code, items in (data.get("documentNamesByType") or {}).items():
            for x in items:
                key = (doc_id, str(x["id"]), code)
                edges[key] = {"effect_all": x.get("effectAllType")}
        for code, items in (data.get("documentNamesBySource") or {}).items():
            for x in items:
                key = (str(x["id"]), doc_id, code)
                edges.setdefault(key, {"effect_all": x.get("effectAllType")})
    return [
        {
            "source_id": s,
            "target_id": t,
            "official_code": c,
            "type": TYPE_NAMES.get(c, f"CODE_{c}"),
            "typed": c in TYPED_CODES,
            "effect_all": v["effect_all"],
        }
        for (s, t, c), v in sorted(edges.items())
    ]


def expiry_flags(archive: Path) -> list[dict]:
    rows = []
    for path in sorted(archive.glob("*.json.gz")):
        doc_id = path.name[: -len(".json.gz")]
        seen = set()
        for h in _read(path).get("history") or []:
            for text in h.get("expiryProvisions") or []:
                if text == "Toàn bộ văn bản" or text in seen:
                    continue
                seen.add(text)
                article = EXPIRY_ARTICLE.search(text)
                rows.append(
                    {
                        "doc_id": doc_id,
                        "text": text,
                        "article_label": article.group(1).lower() if article else None,
                        "state_code": h.get("content"),
                        "source_document": h.get("sourceDocumentName"),
                    }
                )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--diagram", type=Path, required=True, help="thư mục archive của rel_diagram"
    )
    parser.add_argument(
        "--history", type=Path, required=True, help="thư mục archive của rel_history"
    )
    parser.add_argument("--out", type=Path, required=True, help="thư mục corpus v2 để ghi hai tệp")
    args = parser.parse_args()
    rels = official_relations(args.diagram)
    flags = expiry_flags(args.history)
    (args.out / "relations_official.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rels), encoding="utf-8"
    )
    (args.out / "provision_expiry_flags.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in flags), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "edges": len(rels),
                "by_type": dict(collections.Counter(r["type"] for r in rels)),
                "expiry_flags": len(flags),
                "docs_with_flags": len({f["doc_id"] for f in flags}),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
