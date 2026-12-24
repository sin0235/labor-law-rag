"""Dựng `article_edges.jsonl`: cạnh cấp Điều từ văn bản sửa đổi (xem `labor_law_rag.official.amendments`).

Chạy từ gốc repo: PYTHONPATH=src python3 scripts/official_v2/corpus/build_article_edges.py --root data/processed/official_v2/<ngày>
Ghi `<root>/article_edges.jsonl` và `article_edges.summary.json`. Cạnh suy từ nội dung bằng quy tắc, chưa đo độ chính xác.
"""

import argparse
import collections
import json
from pathlib import Path

from labor_law_rag.official.legal_relations.amendments import amendment_edges
from labor_law_rag.official.legal_relations.citations import CitationIndex


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    root = args.root
    docs = [json.loads(x) for x in (root / "documents.jsonl").read_text("utf-8").splitlines()]
    by_id = {d["id"]: d for d in docs}
    labels = collections.defaultdict(set)
    with (root / "provisions.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row["kind"] == "article" and "~" not in row["label"]:
                labels[row["doc_id"]].add(row["label"])
    index = CitationIndex(docs, labels)
    stats = collections.Counter()
    with (
        (root / "article_edges.jsonl").open("w", encoding="utf-8") as sink,
        (root / "provisions.jsonl").open(encoding="utf-8") as handle,
    ):
        for line in handle:
            row = json.loads(line)
            if row["kind"] != "article":
                continue
            stats["articles"] += 1
            doc = by_id[row["doc_id"]]
            found = amendment_edges(
                index, row["text"], doc["issue_date"] or doc["valid_from"], row["doc_id"]
            )
            if not found:
                continue
            stats["amending_articles"] += 1
            for edge in found:
                stats[f"edge_{edge['action']}"] += 1
                sink.write(
                    json.dumps(
                        {
                            "source_doc_id": row["doc_id"],
                            "source_label": row["label"],
                            **edge,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    (root / "article_edges.summary.json").write_text(
        json.dumps(dict(stats), indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(dict(stats)))


if __name__ == "__main__":
    main()
