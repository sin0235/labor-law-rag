"""Hạt giống sinh câu hỏi tổng hợp: chỉ Điều không thuộc A_dev và A_test, sau khi đã khóa split.

Mỗi dòng là một Điều (đơn vị cha) kèm văn bản để bộ sinh đọc. Giới hạn số Điều mỗi văn bản để các bộ luật lớn không lấn
át, chỉ lấy Điều đủ dài để hỏi được. Việc sinh câu hỏi cần GPU (bộ sinh) và chạy ngoài tệp này.
"""

from __future__ import annotations

import argparse
import collections
import json
import random
from pathlib import Path

PER_DOC = 40
MIN_CHARS = 250
MAX_CHARS = 3000
SEED = 20261118


def build(root: Path) -> dict:
    blocked = json.loads((root / "split_articles.json").read_text(encoding="utf-8"))
    blocked = set(blocked["a_test"]) | set(blocked["a_dev"])
    scope = set(json.loads((root / "scope_s3.json").read_text(encoding="utf-8"))["docs"])
    docs = {}
    with (root / "documents.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            d = json.loads(line)
            if d["id"] in scope:
                docs[d["id"]] = d
    per_doc = collections.defaultdict(list)
    skipped = collections.Counter()
    with (root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["doc_id"] not in docs or row["kind"] != "article":
                continue
            if f"{row['doc_id']}:{row['label']}" in blocked:
                skipped["blocked_dev_test"] += 1
                continue
            if not MIN_CHARS <= len(row["text"]) <= MAX_CHARS:
                skipped["length"] += 1
                continue
            per_doc[row["doc_id"]].append(
                {
                    "provision_id": row["provision_id"],
                    "article_key": row["article_key"],
                    "doc_id": row["doc_id"],
                    "doc_number": row["doc_number"],
                    "doc_title": docs[row["doc_id"]]["title"],
                    "valid_from": docs[row["doc_id"]]["valid_from"],
                    "valid_to": docs[row["doc_id"]]["valid_to"],
                    "heading": row["heading"],
                    "text": row["text"],
                }
            )
    rng = random.Random(SEED)
    n = 0
    with (root / "syn_seeds.jsonl").open("w", encoding="utf-8") as sink:
        for doc_id in sorted(per_doc):
            rows = per_doc[doc_id]
            rng.shuffle(rows)
            for row in rows[:PER_DOC]:
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                n += 1
    return {"seeds": n, "docs": len(per_doc), "skipped": dict(skipped)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.root)))


if __name__ == "__main__":
    main()
