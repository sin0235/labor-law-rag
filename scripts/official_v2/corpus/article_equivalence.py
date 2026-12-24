"""Ghi `article_equiv.jsonl` (a, b) cho corpus v2: cặp Điều gần trùng văn bản (Jaccard 3-gram từ >= 0,8).

Chạy từ gốc repo: PYTHONPATH=src python3 scripts/official_v2/article_equivalence.py --root data/processed/official_v2/<ngày>
Điều có khóa `doc_id:label` như gold trong datasets. Dùng để tính điểm có ghi nhận bản sao: truy hồi đúng một bản sao nội dung
của Điều gold (nghị định chép lại luật, bản hợp nhất) thì không bị tính là sai. Chỉ giữ cặp trực tiếp, không bắc cầu: chuỗi gần trùng bắc cầu tạo nhóm hàng trăm Điều (mẫu văn bản lặp) và nới gold quá rộng.
"""

import argparse
import json
from pathlib import Path

from labor_law_rag.official.retrieval.near_dup import near_duplicate_pairs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.8)
    args = parser.parse_args()
    in_corpus = set()
    with (args.root / "units.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            u = json.loads(line)
            in_corpus.add(f"{u['doc_id']}:{u['provision_id'].split(':', 1)[1].split(':', 1)[1]}")
    keys, texts = [], []
    with (args.root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            p = json.loads(line)
            key = f"{p['doc_id']}:{p['label']}"
            if p["kind"] == "article" and key in in_corpus:
                keys.append(key)
                texts.append(p["text"])
    pairs = near_duplicate_pairs(texts, args.threshold)
    with (args.root / "article_equiv.jsonl").open("w", encoding="utf-8") as sink:
        for u, v in pairs:
            sink.write(json.dumps({"a": keys[u], "b": keys[v]}) + "\n")
    print(json.dumps({"articles": len(keys), "pairs": len(pairs)}))


if __name__ == "__main__":
    main()
