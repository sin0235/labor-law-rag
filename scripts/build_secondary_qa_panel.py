"""Dựng panel Q&A phụ (chỉ theo dõi) từ ca nguồn chính thức chưa được chọn vào pool.

Chỉ đọc dữ liệu có sẵn, ghi thư mục mới gồm `queries.jsonl` và `manifest.json`. Câu được giữ khi:
- `disposition` khác SELECTED, có `protection_article_keys` và mọi Điều đều nằm trong corpus C1 v49;
- không Điều nào thuộc Điều gold của PRIMARY_OFFICIAL_QA (test);
- không gần trùng (Jaccard trigram ký tự >= 0,90) với câu train/dev hoặc câu test chính.
Điều có thể trùng Điều của dữ liệu train: panel KHÔNG độc lập với train, chỉ để theo dõi, không chọn checkpoint
và không là benchmark. Nhãn gốc `AUTO_SOURCE_DERIVED`, không có người duyệt.
"""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from labor_law_rag.evaluation.train_mining import article_key

EVAL = ROOT / "data/processed/expand/evaluation"
JACCARD_LIMIT = 0.90


def rows(path):
    with Path(path).open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def trigrams(text):
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text).casefold()).strip()
    return {text[i : i + 3] for i in range(len(text) - 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metadata", type=Path, required=True, help="metadata.jsonl C1 v49")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    source = EVAL / "official_qa_source_2026-11-01_v1"
    eval_set = EVAL / "eval_freeze_2026-11-02_v2/eval_set.jsonl"
    pairs = ROOT / "data/processed/expand/training/train_pairs_2026-11-01_v2/train_pairs.jsonl"

    corpus = {k for m in rows(args.metadata) if (k := article_key(m))}
    primary = [r for r in rows(eval_set) if r["set"] == "PRIMARY_OFFICIAL_QA"]
    test_articles = {a for r in primary for a in r["source_article_keys"]}
    text = {q["query_id"]: q["question"] for q in rows(source / "queries.jsonl")}
    existing = [trigrams(r["query"]) for r in rows(pairs)] + [
        trigrams(text[r["query_id"]]) for r in primary if r["query_id"] in text
    ]

    kept, excluded = [], {"chạm Điều test": 0, "gần trùng câu train/dev/test": 0}
    for r in rows(source / "records.jsonl"):
        keys = r.get("protection_article_keys") or []
        if r["disposition"] == "SELECTED" or not keys or any(a not in corpus for a in keys):
            continue
        if set(keys) & test_articles:
            excluded["chạm Điều test"] += 1
            continue
        tri = trigrams(r["question"])
        if not tri or any(len(tri & o) / len(tri | o) >= JACCARD_LIMIT for o in existing if o):
            excluded["gần trùng câu train/dev/test"] += 1
            continue
        kept.append(
            {
                "query_id": r["query_id"],
                "question": r["question"],
                "source_article_keys": sorted(keys),
                "scope_status": r["scope_status"],
                "topic": r.get("topic"),
                "label_origin": r["label_origin"],
            }
        )
    kept.sort(key=lambda r: r["query_id"])
    out = args.output_dir
    out.mkdir(parents=True, exist_ok=False)
    path = out / "queries.jsonl"
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in kept),
        encoding="utf-8",
        newline="\n",
    )
    manifest = {
        "schema_version": 1,
        "namespace": "expand",
        "artifact_kind": "SECONDARY_OFFICIAL_QA_MONITOR_PANEL",
        "use": "MONITOR_ONLY_NOT_SELECTION_NOT_BENCHMARK_NOT_INDEPENDENT_OF_TRAIN",
        "label_origin": "AUTO_SOURCE_DERIVED",
        "gold_level": "ARTICLE",
        "jaccard_limit": JACCARD_LIMIT,
        "counts": {
            "queries": len(kept),
            "articles": len({a for r in kept for a in r["source_article_keys"]}),
            "excluded": excluded,
        },
        "files_sha256": {"queries.jsonl": sha(path)},
        "inputs_sha256": {
            "metadata": sha(args.metadata),
            "records": sha(source / "records.jsonl"),
            "queries": sha(source / "queries.jsonl"),
            "eval_set": sha(eval_set),
            "train_pairs": sha(pairs),
        },
        "code_sha256": sha(__file__),
        "responsible_person": "Trần Phúc Toàn",
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
