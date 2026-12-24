"""Dựng `gold_candidates.jsonl`: trích dẫn Điều của từng câu hỏi, kèm cờ gold đầy đủ.

`complete` = có ít nhất một Điều giải được và không còn trích dẫn tường minh nào chưa giải được (văn bản ngoài corpus,
không rõ văn bản, Điều không có). Điều nằm trong trích dẫn nguyên văn ("...") được giữ với cờ `quoted` và không tính vào
gold chính.
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

from labor_law_rag.official.legal_relations.citations import CitationIndex


def build(root: Path) -> dict:
    with (root / "documents.jsonl").open(encoding="utf-8") as handle:
        docs = [json.loads(line) for line in handle]
    labels = collections.defaultdict(set)
    with (root / "provisions.jsonl").open(encoding="utf-8") as handle:  # file lớn: đọc từng dòng
        for line in handle:
            row = json.loads(line)
            if row["kind"] == "article" and "~" not in row["label"]:
                labels[row["doc_id"]].add(row["label"])
    index = CitationIndex(docs, labels)
    stats = collections.Counter()
    with (root / "gold_candidates.jsonl").open("w", encoding="utf-8") as sink:
        for line in (root / "qa.jsonl").open(encoding="utf-8"):
            qa = json.loads(line)
            if qa["parse_status"] != "OK":
                continue
            cites, unresolved = index.extract(qa["answer"], qa["publication_date"])
            main = [c for c in cites if not c["quoted"]]
            complete = bool(main) and not unresolved
            stats["questions"] += 1
            stats["with_citation"] += bool(main)
            stats["complete"] += complete
            sink.write(
                json.dumps(
                    {
                        "query_id": qa["query_id"],
                        "publication_date": qa["publication_date"],
                        "citations": cites,
                        "unresolved": unresolved,
                        "complete": complete,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    (root / "gold_candidates.summary.json").write_text(json.dumps(dict(stats), indent=2) + "\n")
    return dict(stats)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.root)))


if __name__ == "__main__":
    main()
