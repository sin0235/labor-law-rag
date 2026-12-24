"""Xuất corpus v2 sang định dạng units, metadata, edges mà `evaluation.train_mining.build_view` (trainer dense) đọc.

Trainer hiện đọc lớp dữ liệu cũ (unit PROVISION_VERSION, `source_entity_id`, cạnh HAS_VERSION và REFERENCES VERIFIED). Ở v2
mỗi Điều chỉ có một bản theo văn bản, nên: `document.number` được thay bằng id văn bản (duy nhất, tránh gộp nhầm hai bản
ghi cùng số hiệu), `structure.path` chỉ gồm `ARTICLE:<nhãn>`, `edges` rỗng (chưa có cạnh cấp Điều đã kiểm chứng), và
bản hợp nhất được nhận qua tiêu đề "Văn bản hợp nhất" để `_index_vbhn_equiv` ghép bản sao với văn bản gốc.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def export(root: Path, out: Path) -> dict:
    docs = {}
    with (root / "documents.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            d = json.loads(line)
            docs[d["id"]] = d
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    with (
        (root / "units.jsonl").open(encoding="utf-8") as src,
        (out / "units.jsonl").open("w", encoding="utf-8") as units,
        (out / "metadata.jsonl").open("w", encoding="utf-8") as meta,
    ):
        for line in src:
            u = json.loads(line)
            doc = docs[u["doc_id"]]
            label = u["provision_id"].split(":", 1)[1].split(":", 1)[1]
            title = doc.get("title") or ""
            if doc.get("doc_type") == "Văn bản hợp nhất" and "hợp nhất" not in title.casefold():
                title = f"Văn bản hợp nhất {title}"
            path = [f"ARTICLE:{label}"] if u["kind"] == "article" else []
            units.write(
                json.dumps(
                    {
                        "unit_id": u["unit_id"],
                        "text_raw": u["text_raw"],
                        "retrieval_text": u["retrieval_text"],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            meta.write(
                json.dumps(
                    {
                        "unit_id": u["unit_id"],
                        "unit_type": "PROVISION_VERSION",
                        "source_entity_id": u["provision_id"],
                        "document": {"number": u["doc_id"], "title": title},
                        "structure": {"path": path},
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            n += 1
    (out / "edges.jsonl").write_text("", encoding="utf-8")
    return {"units": n}


def cache_view(out: Path) -> dict:
    """Dựng `CorpusView` từ thư mục đã xuất và lưu `view.pkl` (dựng mất khoảng 8 phút, nạp pickle nhanh hơn nhiều).

    Pickle chỉ dùng cho tệp do chính mã này ghi ra; không nạp pickle từ nguồn khác."""
    import pickle

    from labor_law_rag.evaluation.train_mining import build_view

    def rows(name: str) -> list[dict]:
        return [json.loads(x) for x in (out / name).read_text("utf-8").splitlines()]

    view = build_view(rows("units.jsonl"), rows("metadata.jsonl"), [])
    with (out / "view.pkl").open("wb") as handle:
        pickle.dump(view, handle, protocol=pickle.HIGHEST_PROTOCOL)
    return {
        "units": len(view.units),
        "text_equiv_units": sum(1 for v in view.text_equiv.values() if v),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", action="store_true", help="dựng và lưu CorpusView vào view.pkl")
    args = parser.parse_args()
    print(json.dumps(export(args.root, args.out)))
    if args.cache:
        print(json.dumps(cache_view(args.out)))


if __name__ == "__main__":
    main()
